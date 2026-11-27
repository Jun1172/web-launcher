"""config - 配置加载、路径常量、版本比较工具

职责单一：
- 读取 config.json 为模块级 CONFIG（全局单例）；config.json 只存本机配置
- 暴露所有派生常量（LAUNCHER_* / REPO_* / SSL_CTX / 路径 BASE/APPS_DIR/...）
- 版本号/发布时间/更新说明来自构建时生成的 launcher/_version.py，不读配置文件
- 提供版本号比较 vt() 与通用 load_config()、reload_config()

不依赖 launcher 其它模块，避免循环导入。
"""
import sys
import json
import ssl
import re
import logging
import threading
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


def atomic_write_bytes(path, data: bytes):
    """原子写文件：写临时文件后同盘 replace，避免半截文件。

    全 launcher 统一的文件落盘方式（config.json / 自更新覆盖等）。
    """
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp.new")
    tmp.write_bytes(data)
    tmp.replace(path)  # 同盘原子替换


# 这些字段属于构建产物（exe）自身，不属于用户配置。旧版 config.json 里
# 可能残留，读取时顺手清理，避免继续误导用户或随本机配置传播。
_EXE_METADATA_KEYS = ("version", "released", "changelog")


def _strip_exe_metadata(cfg):
    """原地移除 launcher 节中属于构建产物的字段；返回是否改动。"""
    launcher = cfg.get("launcher")
    if not isinstance(launcher, dict):
        return False
    cleaned = {k: v for k, v in launcher.items() if k not in _EXE_METADATA_KEYS}
    if cleaned == launcher:
        return False
    cfg["launcher"] = cleaned
    return True


def _load_builtin_version():
    """读取随代码/exe 烘焙的发布信息（由 publish.py 生成）。"""
    try:
        from ._version import VERSION, RELEASED, CHANGELOG
    except (ImportError, AttributeError):
        return "0.0.0", "", ""
    return VERSION or "0.0.0", RELEASED or "", CHANGELOG or ""


DEFAULT_CONFIG = {
    "launcher": {
        "host": "127.0.0.1",
        "port": 8000,
        "title": "WebLauncher",
    },
    "repo": {
        "url": "https://1.15.30.237",
        "auth": None,
        "verify_ssl": False,
    },
}


# ── 日志系统（统一写 launcher.log，按大小轮转）──
# launcher.log：结构化日志 + 打包态第三方 print 共用一个流，5MB 轮转，保留 3 个备份
# 开发模式同时输出到控制台；打包模式只写文件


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
    """统一日志流：logging 和 sys.stdout/stderr 共用同一个文件与锁。

    打包态第三方库（pywebview 等）会直接 print。以前 print 走独立的
    launcher-stdout.log，用户排查问题要在两个文件间切换；现在所有输出
    都进 launcher.log，由同一个对象串行写入并负责轮转。
    """

    def __init__(self, path, max_bytes=5 * 1024 * 1024, backups=3,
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


# 所有日志的唯一落盘流；__main__ 会把 sys.stdout/stderr 也指到它
_LOG_STREAM = RotatingTextStream(
    BASE / "launcher.log", max_bytes=5 * 1024 * 1024, backups=3
)


def get_log_stream():
    """返回共享日志流，供 stdout/stderr 重定向复用。"""
    return _LOG_STREAM


class _SharedLogHandler(logging.StreamHandler):
    """logging Handler：只在退出前 flush，不关闭共享日志流。"""

    def close(self):
        self.flush()  # _LOG_STREAM 生命周期与进程一致，不交由 logging 关闭


def _init_logging():
    handler = _SharedLogHandler(_LOG_STREAM)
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


def load_config():
    """从 CONFIG_JSON 读取配置；不存在时创建默认配置。

    config.json 只属于本机，不随发布包分发：打包态首次运行时直接按内置
    默认值生成，不再从程序包释放发布机的配置（避免口令/发布服务器等泄露）。

    容错：自动剥离 // 行注释和 /* 块注释 */，避免用户加备注导致解析失败。
    解析失败时回退到 DEFAULT_CONFIG（而不是空字典），避免整份配置被清空。
    """
    if CONFIG_JSON.exists():
        try:
            raw = CONFIG_JSON.read_text(encoding="utf-8")
            cfg = json.loads(_strip_json_comments(raw))
            if _strip_exe_metadata(cfg):
                atomic_write_bytes(
                    CONFIG_JSON,
                    json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8"),
                )
                log_warn("已从 config.json 清理构建产物字段（version/released/changelog）")
            return cfg
        except (json.JSONDecodeError, OSError) as e:
            log_warn(f"config.json 解析失败，回退到默认配置: {e}")
            log_warn(f"出问题的文件: {CONFIG_JSON}")
            return json.loads(json.dumps(DEFAULT_CONFIG))
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        CONFIG_JSON.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(
            CONFIG_JSON,
            json.dumps(config, ensure_ascii=False, indent=2).encode("utf-8"),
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

    版本号/发布时间/更新说明来自构建产物 launcher/_version.py，
    源码态和打包态一致；OTA 更新后由新代码/新 exe 自带新版本信息。
    """
    global CONFIG, LAUNCHER_CFG, REPO_CFG
    global LAUNCHER_HOST, LAUNCHER_PORT, LAUNCHER_TITLE, LAUNCHER_VERSION
    global LAUNCHER_CHANGELOG, LAUNCHER_RELEASED
    global REPO_URL, REPO_AUTH, VERIFY_SSL, SSL_CTX

    CONFIG = load_config()
    # 打印实际生效的配置文件路径：排查"改了配置没生效"时第一眼看这里
    safe_print(f"使用配置文件: {CONFIG_JSON}"
               + ("" if CONFIG_JSON.exists() else "（文件不存在，使用内置默认配置）"))
    LAUNCHER_CFG = CONFIG.get("launcher", {})
    REPO_CFG = CONFIG.get("repo", {})

    LAUNCHER_HOST = LAUNCHER_CFG.get("host", "127.0.0.1")
    LAUNCHER_PORT = int(LAUNCHER_CFG.get("port", 8000))
    LAUNCHER_TITLE = LAUNCHER_CFG.get("title", "WebLauncher")
    LAUNCHER_VERSION, LAUNCHER_RELEASED, LAUNCHER_CHANGELOG = _load_builtin_version()
    safe_print(f"Launcher 版本: {LAUNCHER_VERSION}（构建元数据）")

    REPO_URL = REPO_CFG.get("url", "")
    REPO_AUTH = REPO_CFG.get("auth")
    VERIFY_SSL = REPO_CFG.get("verify_ssl", False)

    SSL_CTX = ssl.create_default_context()
    if not VERIFY_SSL:
        SSL_CTX.check_hostname = False
        SSL_CTX.verify_mode = ssl.CERT_NONE


# 首次加载
reload_config()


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
# （发布包根本不含 config.json，OTA 也不会合并它）。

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
