"""config - 配置加载、路径常量、版本比较工具

职责单一：
- 读取 config.json 为模块级 CONFIG（全局单例）
- 暴露所有派生常量（LAUNCHER_* / REPO_* / PORTS_* / SSL_CTX / 路径 BASE/APPS_DIR/...）
- 提供版本号比较 vt() 与通用 load_config()、reload_config()
- launcher 自更新覆盖 config.json 后，调用 reload_config() 刷新全局变量

不依赖 launcher 其它模块，避免循环导入。
"""
import sys
import json
import ssl
import re
import logging
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

# 打包态下，BASE 用于日志、布局和更新等可写文件；资源则位于
# PyInstaller onefile 解压出来的 sys._MEIPASS 临时目录。
if getattr(sys, "frozen", False):
    BASE = Path(sys.executable).parent
    RESOURCE_BASE = Path(getattr(sys, "_MEIPASS", BASE))
else:
    BASE = Path(__file__).resolve().parent.parent
    RESOURCE_BASE = BASE

CONFIG_JSON = BASE / "config.json"
# APPS_DIR 是客户应用的可写目录；打包后的系统应用位于临时资源目录。
APPS_DIR = BASE / "apps"
SYSTEM_APPS_DIR = RESOURCE_BASE / "apps" / "system"

DEFAULT_CONFIG = {
    "launcher": {
        "host": "127.0.0.1",
        "port": 8000,
        "title": "WebLauncher",
        "version": "1.0.0",
        "released": "",
        "changelog": "",
    },
    "repo": {
        "url": "https://1.15.30.237",
        "auth": None,
        "verify_ssl": False,
    },
}


# ── 日志系统（按大小轮转，不按时间轮转）──
# launcher.log：结构化日志，5MB 轮转，保留 3 个备份
# 开发模式同时输出到控制台；打包模式只写文件
def _init_logging():
    log_file = BASE / "launcher.log"
    handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    ))
    logger = logging.getLogger("launcher")
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    logger.propagate = False  # 避免重复输出到 root logger
    if not getattr(sys, "frozen", False):
        # 开发模式：同时输出到控制台
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"
        ))
        console.setLevel(logging.INFO)
        logger.addHandler(console)
    return logger


_logger = _init_logging()


def rotate_log_file(path, max_bytes, backups, force=False):
    """按大小轮转任意日志文件：path → path.1 → path.2 ...

    返回是否真的发生了轮转。Windows 下必须先关闭旧句柄才能 rename，
    因此调用方（stdout 包装流 / 应用进程日志）负责在调用前关闭自己的流。
    """
    p = Path(path)
    try:
        if not force and (not p.exists() or p.stat().st_size < max_bytes):
            return False
        for i in range(backups, 0, -1):
            src = p if i == 1 else p.with_suffix(p.suffix + f".{i - 1}")
            dst = p.with_suffix(p.suffix + f".{i}")
            if dst.exists():
                dst.unlink()
            if src.exists():
                src.replace(dst)
        return True
    except OSError:
        return False


class RotatingTextStream:
    """给 sys.stdout / sys.stderr 用的按大小轮转文本流。

    打包态第三方库（pywebview 等）会直接 print，这些输出不能走
    logging 的 RotatingFileHandler，否则两套句柄写同一个文件会互相
    干扰轮转。这里提供一个轻量文件流：写满即切换，最多保留 backups 份。
    """

    def __init__(self, path, max_bytes=2 * 1024 * 1024, backups=2,
                 encoding="utf-8"):
        self._path = Path(path)
        self._max_bytes = max_bytes
        self._backups = backups
        self._encoding = encoding
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._stream = self._path.open("a", encoding=encoding, errors="replace")

    def write(self, s):
        if not s:
            return 0
        with self._lock:
            try:
                self._stream.flush()
                size = self._path.stat().st_size
                need = len(s.encode(self._encoding, "replace"))
                if size + need >= self._max_bytes:
                    self._stream.close()
                    rotate_log_file(self._path, self._max_bytes,
                                    self._backups, force=True)
                    self._stream = self._path.open(
                        "a", encoding=self._encoding, errors="replace")
                self._stream.write(s)
                self._stream.flush()
            except Exception:
                pass  # 日志写入失败不能拖垮主程序
        return len(s)

    def flush(self):
        with self._lock:
            try:
                self._stream.flush()
            except Exception:
                pass

    def close(self):
        with self._lock:
            try:
                self._stream.close()
            except Exception:
                pass

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def isatty(self):
        return False

    def fileno(self):
        return self._stream.fileno()

    @property
    def encoding(self):
        return self._encoding


def safe_print(msg):
    """普通 INFO 级日志，写入轮转日志文件 launcher.log。"""
    _logger.info(msg)


def log_debug(msg):
    """DEBUG 级日志（开发排查用）。"""
    _logger.debug(msg)


def log_warn(msg):
    """WARNING 级日志（可恢复异常/降级提示）。"""
    _logger.warning(msg)


def log_error(msg):
    """ERROR 级日志（失败/需要关注的错误）。"""
    _logger.error(msg)


def _strip_json_comments(text):
    """剥离 JSON 中的 // 行注释和 /* 块注释 */。

    JSON 标准不支持注释，但用户常习惯性加 // 备注（尤其是 config.json）。
    本函数在解析前预处理，避免注释导致整个配置回退到默认值。

    注意：不处理字符串内部的 //（如 changelog 中的 URL），仅处理
    出现在引号外部的注释标记。实现用简单状态机扫描。
    """
    out = []
    i, n = 0, len(text)
    in_str = False  # 是否在 "..." 字符串内
    str_char = None
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == '\\' and i + 1 < n:  # 转义字符（如 \"），原样保留下一字符
                out.append(text[i + 1])
                i += 2
                continue
            if ch == str_char:
                in_str = False
            i += 1
            continue
        # 不在字符串内
        if ch in ('"', "'"):
            in_str = True
            str_char = ch
            out.append(ch)
            i += 1
            continue
        if ch == '/' and i + 1 < n:
            nxt = text[i + 1]
            if nxt == '/':  # 行注释 → 跳到行尾
                j = text.find('\n', i)
                if j == -1:
                    break
                i = j
                continue
            if nxt == '*':  # 块注释 → 跳到 */
                j = text.find('*/', i + 2)
                if j == -1:
                    break
                i = j + 2
                continue
        out.append(ch)
        i += 1
    return ''.join(out)


def _bootstrap_config_from_bundle():
    """打包态首次运行：把随包携带的 config.json 释放到 exe 同目录。

    场景：用户把 launcher.exe 单独拷到别的目录运行，该目录没有 config.json。
    若不做这一步，程序会生成一份“出厂默认”配置，导致开发机上精心调整的
    ui / repo / publish 等配置全部丢失（表现为“exe 不读我的配置”）。
    """
    if not getattr(sys, "frozen", False):
        return
    # 关键：同目录已有配置时必须直接返回。load_config() 会被 /api/ui/config
    # 等接口高频调用，若不判断存在性，每次请求都会用包内配置覆盖用户的修改。
    if CONFIG_JSON.exists():
        return
    src = RESOURCE_BASE / "config.json"
    if not src.exists():
        return
    try:
        CONFIG_JSON.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        safe_print(f"已从程序包释放默认配置: {CONFIG_JSON}")
    except OSError as e:
        log_warn(f"释放配置失败: {e}")


def load_config():
    """从 CONFIG_JSON 读取配置；不存在时创建默认配置。

    容错：自动剥离 // 行注释和 /* 块注释 */，避免用户加备注导致解析失败。
    解析失败时回退到 DEFAULT_CONFIG（而不是空字典），避免整份配置被清空。
    """
    _bootstrap_config_from_bundle()
    if CONFIG_JSON.exists():
        try:
            raw = CONFIG_JSON.read_text(encoding="utf-8")
            return json.loads(_strip_json_comments(raw))
        except (json.JSONDecodeError, OSError) as e:
            log_warn(f"config.json 解析失败，回退到默认配置: {e}")
            log_warn(f"出问题的文件: {CONFIG_JSON}")
            return json.loads(json.dumps(DEFAULT_CONFIG))
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        CONFIG_JSON.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_JSON.write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        log_warn(f"未找到 config.json，已在以下位置生成默认配置: {CONFIG_JSON}")
    except OSError:
        # 只读目录下仍允许 Launcher 使用内存中的默认配置。
        pass
    return config


# ── 全局配置变量（reload_config 会重新赋值这些变量）──
CONFIG = {}
LAUNCHER_CFG = {}
REPO_CFG = {}
LAUNCHER_HOST = "127.0.0.1"
LAUNCHER_PORT = 8000
LAUNCHER_TITLE = "WebLauncher"
LAUNCHER_VERSION = "0.0.1"
LAUNCHER_CHANGELOG = ""
LAUNCHER_RELEASED = ""
REPO_URL = ""
REPO_AUTH = None
VERIFY_SSL = False
SSL_CTX = None


def reload_config():
    """重新从磁盘读取 config.json，刷新所有模块级全局变量。

    用于 launcher 自更新覆盖 config.json 后，使后续 API 读取到新版本号。
    """
    global CONFIG, LAUNCHER_CFG, REPO_CFG
    global LAUNCHER_HOST, LAUNCHER_PORT, LAUNCHER_TITLE, LAUNCHER_VERSION
    global LAUNCHER_CHANGELOG, LAUNCHER_RELEASED
    global REPO_URL, REPO_AUTH, VERIFY_SSL, SSL_CTX

    CONFIG = load_config()
    # 打印实际生效的配置文件路径：排查"改了配置没生效"时第一眼看这里
    safe_print(f"使用配置文件: {CONFIG_JSON}"
               + ("" if CONFIG_JSON.exists() else "（文件不存在，使用内置默认配置）"))
    safe_print(f"配置版本: {CONFIG.get('launcher', {}).get('version', '0.0.1')}")
    LAUNCHER_CFG = CONFIG.get("launcher", {})
    REPO_CFG = CONFIG.get("repo", {})

    LAUNCHER_HOST = LAUNCHER_CFG.get("host", "127.0.0.1")
    LAUNCHER_PORT = int(LAUNCHER_CFG.get("port", 8000))
    LAUNCHER_TITLE = LAUNCHER_CFG.get("title", "WebLauncher")
    LAUNCHER_VERSION = LAUNCHER_CFG.get("version", "0.0.1")
    LAUNCHER_CHANGELOG = LAUNCHER_CFG.get("changelog", "")
    LAUNCHER_RELEASED = LAUNCHER_CFG.get("released", "")

    # 编译态（PyInstaller onefile）：版本号只认构建时烘焙进 exe 的 _version.py
    # （publish.py 构建前自动生成）。不再回退读 config.json —— 避免老 exe 带着
    # 旧 config 显示错误版本号、误导用户。开发态（源码运行）仍用 config.json，
    # 由 zip 更新合并远端 launcher 节来刷新。
    if getattr(sys, "frozen", False):
        try:
            from ._version import VERSION as _bv, RELEASED as _br, CHANGELOG as _bc
        except ImportError:
            # 手动直接跑 spec 没经过 publish.py 时才会缺失；显示 0.0.0 并提示可升级
            LAUNCHER_VERSION = "0.0.0"
            LAUNCHER_CHANGELOG = ""
            LAUNCHER_RELEASED = ""
        else:
            LAUNCHER_VERSION = _bv or "0.0.0"
            LAUNCHER_RELEASED = _br or ""
            LAUNCHER_CHANGELOG = _bc or ""

    REPO_URL = REPO_CFG.get("url", "")
    REPO_AUTH = REPO_CFG.get("auth")
    VERIFY_SSL = REPO_CFG.get("verify_ssl", False)

    SSL_CTX = ssl.create_default_context()
    if not VERIFY_SSL:
        SSL_CTX.check_hostname = False
        SSL_CTX.verify_mode = ssl.CERT_NONE


# 首次加载
reload_config()


def atomic_write_bytes(path, data: bytes):
    """原子写文件：写临时文件后同盘 replace，避免半截文件。

    全 launcher 统一的文件落盘方式（config.json / layout.json / 自更新覆盖等）。
    """
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp.new")
    tmp.write_bytes(data)
    tmp.replace(path)  # 同盘原子替换


def save_repo_config(url, auth_user, auth_pass, verify_ssl):
    """原子更新 config.json 的 repo 节，然后 reload_config()。

    auth_user 为空 → auth 设 None；否则设 [user, pass]。
    auth_pass 为空且已有认证 → 保留旧密码（设置页不再回传明文，
    留空表示"不修改"）；需要清空密码时直接清空 auth_user。
    url 末尾的 / 会被去掉，避免 repo_get 拼接出双斜杠。
    """
    cfg = load_config()
    old_auth = (cfg.get("repo") or {}).get("auth") or None
    if auth_user:
        password = auth_pass if auth_pass else (
            old_auth[1] if old_auth and old_auth[0] == auth_user else ""
        )
        auth = [auth_user, password] if password else None
    else:
        auth = None
    cfg["repo"] = {
        "url": str(url or "").rstrip("/"),
        "auth": auth,
        "verify_ssl": bool(verify_ssl),
    }
    atomic_write_bytes(
        CONFIG_JSON, json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
    )
    reload_config()


# ── 商店分组口令（私有分组解锁） ──────────────────────────────
# 口令只存本机 config.json 的 store_codes 列表；不进仓库、不随包分发
# （launcher OTA zip 打包 config.json 时会剥掉该字段）。

def load_store_codes():
    """读取本机已保存的分组口令列表（保持用户添加顺序）。"""
    try:
        codes = load_config().get("store_codes") or []
    except Exception:
        return []
    return [str(c) for c in codes if str(c).strip()]


def save_store_codes(codes):
    """原子覆盖口令列表（顺序保留；去重去空）。"""
    seen, out = set(), []
    for c in codes or []:
        c = str(c).strip()
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    cfg = load_config()
    cfg["store_codes"] = out
    atomic_write_bytes(
        CONFIG_JSON, json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
    )
    return out


def vt(version_str):
    """版本字符串 → 三元组 int，便于比较。缺段补 0，非数字忽略。

    例: vt('1.2.3') = (1, 2, 3); vt('1.0') = (1, 0, 0); vt(None) = (0, 0, 0)
    """
    parts = [int(x) for x in re.findall(r"\d+", version_str or "0")[:3]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)
