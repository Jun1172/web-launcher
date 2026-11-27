"""app_operations - 安装 / 卸载 / Launcher 自更新
核心函数:
do_install(aid):              安装（升级）应用到最新版本（带进度上报）
do_uninstall(aid):            卸载普通应用（受保护分组拒绝）
get_launcher_version_info():  读取本地+远端 launcher 版本，比较是否可升级
do_launcher_update():         下载新版 launcher（源码态覆盖 zip / 打包态存为带版本号 exe）
get_progress(aid):            查询安装进度（供 /api/install/progress 轮询）
"""
import json
import re
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path
from . import config
from .config import BASE, APPS_DIR, log_warn, vt, atomic_write_bytes
from .app_registry import reload_apps, derive_group, find_app
from .process_manager import close_app
from .deps_installer import install_app_deps
from . import repo
from .repo import repo_get, repo_index
from .zipio import atomic_extract_zip, verify_sha256, find_unsafe_names

# ━━━━━━━━━━━━━━━━━━━━━ 核心配置 ━━━━━━━━━━━━━━━━━━━━━
# 定义哪些分组的应用是“受保护的”，不允许通过商店卸载
# 未来如果有 admin、dev 等分组也不允许卸载，直接往这里加即可
PROTECTED_GROUPS = {"system"}


# ━━━━━━━━━━━━━━━━━━━━━ 安装进度上报 ━━━━━━━━━━━━━━━━━━━━━
# {aid: {"percent": int, "stage": str, "done": bool, "ok": bool|None, "msg": str}}
# 商店前端在安装请求发出后轮询 /api/install/progress 拿这里的数据画进度条。
_PROGRESS = {}
_progress_lock = threading.Lock()


def _report(aid, percent, stage, done=False, ok=None, msg=""):
    """更新某应用的安装进度（安装开始时重置为 0）。"""
    with _progress_lock:
        _PROGRESS[aid] = {
            "percent": max(0, min(100, int(percent))),
            "stage": stage,
            "done": done,
            "ok": ok,
            "msg": msg,
        }


def get_progress(aid):
    """查询安装进度；从未安装过返回初始态。返回 dict 副本。"""
    with _progress_lock:
        p = _PROGRESS.get(aid)
        if p is None:
            return {"percent": 0, "stage": "未开始", "done": False, "ok": None, "msg": ""}
        return dict(p)


_UPDATE_STATE = {
    "running": False,
    "percent": 0,
    "stage": "未开始",
    "done": False,
    "ok": None,
    "msg": "",
}
_update_lock = threading.Lock()


def _set_update_progress(percent, stage, done=False, ok=None, msg=""):
    with _update_lock:
        _UPDATE_STATE.update({
            "running": not done,
            "percent": max(0, min(100, int(percent))),
            "stage": stage,
            "done": done,
            "ok": ok,
            "msg": msg,
        })


def get_launcher_update_progress():
    with _update_lock:
        return dict(_UPDATE_STATE)


def _download_repo_payload(path, start_percent, end_percent, progress_cb=None):
    """流式下载 Repo 文件并报告更新进度。"""
    resp = repo_get(path)
    try:
        total = int(resp.headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        total = 0
    chunks = []
    received = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        chunks.append(chunk)
        received += len(chunk)
        if progress_cb:
            if total:
                pct = start_percent + int((end_percent - start_percent) * received / total)
            else:
                pct = start_percent
            progress_cb(pct, f"下载更新包 {_fmt_mb(received)} / {_fmt_mb(total) if total else '?'}")
    if progress_cb:
        progress_cb(end_percent, "下载完成")
    return b"".join(chunks)


def start_launcher_update():
    """后台启动 Launcher 更新，避免 HTTP 请求阻塞页面。"""
    with _update_lock:
        if _UPDATE_STATE["running"]:
            return {"ok": True, "started": False, "msg": "更新已经在进行中"}
        _UPDATE_STATE.update({"running": True, "percent": 1, "stage": "准备更新",
                              "done": False, "ok": None, "msg": ""})

    def _worker():
        try:
            ok, msg, _ = do_launcher_update(
                progress_cb=lambda p, s: _set_update_progress(p, s))
            _set_update_progress(100 if ok else get_launcher_update_progress()["percent"],
                                 "更新完成" if ok else "更新失败", done=True,
                                 ok=ok, msg=msg)
        except Exception as e:
            _set_update_progress(get_launcher_update_progress()["percent"], "更新失败",
                                 done=True, ok=False, msg=str(e))

    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "started": True, "msg": "更新已开始"}


# ━━━━━━━━━━━━━━━━━━━━━ 应用安装/更新 ━━━━━━━━━━━━━━━━━━━━━
def _resolve_pkg_meta(aid):
    """在合并索引（公开 + 已解锁私有分组）中查找 app 条目最新的元数据。
    返回 (success, meta_for_unpack, msg)。
    """
    try:
        idx = repo.merged_index()
    except Exception as e:
        return False, None, f"连不上仓库: {e}"
        
    apps = idx.get("apps", [])
    match = next((m for m in apps if m["id"] == aid), None)
    if not match:
        return False, None, "仓库中不存在该 id"

    target_pkg = match.get("pkg")
    target_sha = match.get("sha256")
    target_ver = match.get("version", "0.0.1")
    app_group = derive_group(match)

    if not target_pkg:
        return False, None, "条目缺少 pkg 字段"

    meta = {
        "pkg": target_pkg,
        "sha256": target_sha,
        "version": target_ver,
        "group": app_group,
    }
    return True, meta, "ok"

def _fmt_mb(n):
    """字节数 → 'x.x MB' 友好文本（进度条展示用）。"""
    if n is None:
        return "?"
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{n / 1024:.0f} KB"


def _download_with_progress(aid, pkg):
    """流式下载安装包并上报进度（占整体 10%~75%），带实时速度。返回 bytes。"""
    resp = repo_get(pkg)
    total = None
    try:
        total = int(resp.headers.get("Content-Length") or 0) or None
    except Exception:
        pass
    chunks, got = [], 0
    start = time.monotonic()
    while True:
        buf = resp.read(65536)
        if not buf:
            break
        chunks.append(buf)
        got += len(buf)
        elapsed = time.monotonic() - start
        # 前 0.3s 不显示速度（太小不准），之后显示平均速度
        speed = f" · {_fmt_mb(got / elapsed)}/s" if elapsed > 0.3 else ""
        if total:
            pct = 10 + int(got / total * 65)
            _report(aid, pct, f"下载安装包 {_fmt_mb(got)} / {_fmt_mb(total)}{speed}")
        else:
            _report(aid, 40, f"下载安装包 {_fmt_mb(got)}{speed}")
    return b"".join(chunks)


def _do_install(aid):
    """安装/升级实现（进度上报由 do_install 包装）。"""
    _report(aid, 2, "解析仓库信息")
    ok, meta, msg = _resolve_pkg_meta(aid)
    if not ok:
        return False, msg

    _report(aid, 8, "停止运行中的应用")
    close_app(aid)
    try:
        data = _download_with_progress(aid, meta["pkg"])
    except Exception as e:
        return False, f"下载失败: {e}"

    _report(aid, 78, "校验并解压部署")
    # 核心改动：目标根目录变为 APPS_DIR / group
    dest_root = APPS_DIR / meta["group"]
    target_dir = dest_root / aid

    ok, msg = atomic_extract_zip(data, target_dir, expected_sha256=meta["sha256"])
    if not ok:
        return False, msg

    _report(aid, 86, "刷新应用列表")
    reload_apps()
    # 声明了 deps 的应用: 自动安装依赖到 <app>/site/
    app = find_app(aid)
    if app and app.get("deps"):
        _report(aid, 90, "安装依赖")
        dok, dmsg = install_app_deps(
            app, progress_cb=lambda m: _report(aid, 92, f"安装依赖：{m}"))
        if not dok:
            log_warn(f"{aid} 依赖安装失败: {dmsg}")
            return False, f"应用已安装但依赖安装失败: {dmsg}"
    return True, "ok"


def do_install(aid):
    """安装/升级应用到最新版本。全程向 _PROGRESS 上报进度（含失败原因）。"""
    if not aid:
        return False, "缺少 id"
    _report(aid, 0, "准备安装")
    try:
        ok, msg = _do_install(aid)
    except Exception as e:
        ok, msg = False, f"安装异常: {e}"
    if ok:
        _report(aid, 100, "完成", done=True, ok=True)
    else:
        cur = get_progress(aid)["percent"]
        _report(aid, cur, "失败", done=True, ok=False, msg=msg)
    return ok, msg


# ━━━━━━━━━━━━━━━━━━━━━ 卸载 ━━━━━━━━━━━━━━━━━━━━━
def do_uninstall(aid):
    """卸载普通应用。受保护分组直接拒绝。"""
    if not aid:
        return False, "缺少 id"

    # 在 APPS_DIR 下递归查找应用目录（不限定具体分组目录）
    app_dir = None
    for d in APPS_DIR.rglob(aid):
        if d.is_dir() and (d / "app.json").exists():
            app_dir = d
            break

    if app_dir is None:
        return False, "未安装"

    # 核心改动：读取本地 app.json 判断是否受保护
    try:
        local_meta = json.loads((app_dir / "app.json").read_text(encoding="utf-8"))
        local_group = derive_group(local_meta)
    except Exception:
        local_group = "user"  # 读取失败默认放行

    if local_group in PROTECTED_GROUPS:
        return False, f"[{local_group}] 分组应用不可卸载"

    close_app(aid)
    shutil.rmtree(app_dir, ignore_errors=True)
    reload_apps()
    return True, "ok"


# ━━━━━━━━━━━━━━━━━━━━━ Launcher 版本信息 ━━━━━━━━━━━━━━━━━━━━━
def get_launcher_version_info():
    """读取 Launcher 版本；从 Repo 的 index.json 读取远端版本。

源码模式和编译模式共用同一套 Repo OTA 流程。
"""
    out = {
        "local": config.LAUNCHER_VERSION,
        "remote": None,
        "upgradable": False,
        "changelog_local": config.LAUNCHER_CHANGELOG,
        "changelog_remote": "",
        "released_local": config.LAUNCHER_RELEASED,
        "released_remote": "",
        "error": None,
    }
    try:
        idx = repo_index()
    except Exception as e:
        out["error"] = str(e)
        return out

    launcher_meta = idx.get("launcher") or {}
    remote_ver = launcher_meta.get("version")
    out["remote"] = remote_ver
    out["changelog_remote"] = launcher_meta.get("changelog", "")
    out["released_remote"] = launcher_meta.get("released", "")
    out["source"] = "repo"
    out["asset"] = launcher_meta.get("binary") or launcher_meta.get("pkg")

    if remote_ver and vt(remote_ver) > vt(config.LAUNCHER_VERSION):
        out["upgradable"] = True
    return out


def do_launcher_update(progress_cb=None):
    """从 Repo 下载远端 launcher 更新并执行。"""
    def progress(percent, stage):
        if progress_cb:
            progress_cb(percent, stage)

    progress(3, "连接仓库")
    try:
        idx = repo_index()
    except Exception as e:
        return False, f"连不上仓库: {e}", False

    meta = idx.get("launcher") or {}
    if not meta:
        return False, "远端无 launcher 发布", False

    progress(8, "读取发布信息")
    if getattr(sys, "frozen", False):
        return _update_frozen_repo(meta, progress_cb=progress)
    return _update_dev(meta, progress_cb=progress)


def _update_frozen_repo(meta, progress_cb=None):
    """打包态更新：下载新版 exe，存为带版本号的文件（如 launcher-1.1.17.exe）。

    不做自动替换、不生成任何临时脚本：新旧 exe 共存于程序目录，
    用户关闭当前程序后自行运行新版即可。这消除了"下载完成却替换失败"
    这一整类问题（文件锁 / 杀软拦截 / 进程退出时机），流程可预期、可回退。
    """
    binary = meta.get("binary")
    if not binary:
        return False, "Repo 的 launcher 条目没有 binary，无法更新已打包的 launcher.exe；请发布 exe 二进制", False
    try:
        data = _download_repo_payload(binary, 10, 72, progress_cb)
    except Exception as e:
        return False, f"下载 Repo launcher.exe 失败: {e}", False
    if progress_cb:
        progress_cb(78, "校验 launcher.exe")
    expected = meta.get("binary_sha256")
    if expected:
        err = verify_sha256(data, expected)
        if err:
            return False, f"launcher.exe {err}", False
    if not data.startswith(b"MZ"):
        return False, "Repo 下载的 launcher binary 不是有效的 Windows exe", False

    # 版本号只允许出现在文件名的安全字符，防路径注入
    raw_ver = str(meta.get("version") or "")
    safe_ver = re.sub(r"[^A-Za-z0-9._-]", "", raw_ver)
    if not safe_ver:
        return False, f"远端版本号非法: {raw_ver!r}", False
    new_exe = Path(sys.executable).parent / f"launcher-{safe_ver}.exe"
    try:
        new_exe.write_bytes(data)
    except OSError as e:
        return False, f"保存新版 launcher 失败: {e}", False

    if progress_cb:
        progress_cb(95, "下载完成")
    return True, (
        f"新版 launcher v{safe_ver} 已下载: {new_exe.name}。"
        "关闭当前程序后运行它即可完成升级，旧版本保留可随时切回"
    ), False


# 旧版"自动替换"更新机制（launcher.new / updater.bat / .old 备份 / 独立
# stdout 日志）的遗留残留。新机制不再产生这些文件；启动时扫一次清掉即可。
_LEGACY_UPDATE_NAMES = (
    "launcher.new",
    "updater.bat",
    "updater.sh",
    "updater-trace.log",
    "launcher.exe.old",
    "launcher.old",
    "launcher-stdout.log",
    "launcher-stdout.log.1",
    "launcher-stdout.log.2",
)


def cleanup_legacy_update_artifacts():
    """清扫旧版自更新机制遗留的临时文件（启动时调用一次）。"""
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else BASE
    removed = []
    for name in _LEGACY_UPDATE_NAMES:
        p = base / name
        try:
            if p.exists():
                p.unlink()
                removed.append(name)
        except OSError:
            continue
    if removed:
        log_warn(f"清扫旧版更新机制遗留文件: {', '.join(removed)}")
    return removed


def _update_dev(meta, progress_cb=None):
    """开发态：下载 zip → 校验 → 覆盖源码 → reload。

    config.json 是本机配置，不随 zip 上传，OTA 也不会合并/覆盖它。
    """
    pkg = meta.get("pkg")
    if not pkg:
        return False, "远端无 launcher zip 包", False
    sha = meta.get("sha256")
    try:
        data = _download_repo_payload(pkg, 10, 72, progress_cb)
    except Exception as e:
        return False, f"下载失败: {e}", False

    if progress_cb:
        progress_cb(78, "校验 launcher 包")

    if sha:
        err = verify_sha256(data, sha)
        if err:
            return False, f"launcher 包 {err}", False

    tmp_root = BASE / ".launcher-update.tmp"
    if tmp_root.exists():
        shutil.rmtree(tmp_root, ignore_errors=True)
    tmp_root.mkdir()
    zip_tmp = tmp_root / "pkg.zip"
    zip_tmp.write_bytes(data)

    if progress_cb:
        progress_cb(84, "解压 launcher 包")
    try:
        with zipfile.ZipFile(zip_tmp) as z:
            if find_unsafe_names(z.namelist()):
                return False, "launcher 包含非法路径", False
            z.extractall(tmp_root / "unzipped")
    except Exception as e:
        return False, f"launcher 解压失败: {e}", False

    unzipped = tmp_root / "unzipped"
    if progress_cb:
        progress_cb(88, "覆盖 Launcher 文件")

    # 覆盖 launcher.py
    lp = unzipped / "launcher.py"
    if lp.exists():
        try:
            atomic_write_bytes(BASE / "launcher.py", lp.read_bytes())
        except Exception as e:
            return False, f"覆盖 launcher.py 失败: {e}", False

    # 覆盖 launcher/ 包目录
    remote_pkg = unzipped / "launcher"
    if remote_pkg.exists():
        local_pkg = BASE / "launcher"
        try:
            if local_pkg.exists():
                shutil.rmtree(local_pkg, ignore_errors=True)
            shutil.copytree(remote_pkg, local_pkg)
        except Exception as e:
            return False, f"覆盖 launcher/ 包目录失败: {e}", False

    # 不合并 config.json：它只存本机配置（含口令/布局/发布服务器），
    # 发布包不再携带，OTA 也不得用远端内容覆盖用户本机设置。

    # 覆盖 apps/*（递归任意子目录）
    apps_in_zip = unzipped / "apps"
    if apps_in_zip.exists() and apps_in_zip.is_dir():
        for sub_dir in apps_in_zip.iterdir():
            if not sub_dir.is_dir():
                continue
            for app_sub in sub_dir.iterdir():
                if not app_sub.is_dir():
                    continue
                target = APPS_DIR / sub_dir.name / app_sub.name
                try:
                    if target.exists():
                        shutil.rmtree(target, ignore_errors=True)
                    shutil.copytree(app_sub, target)
                except Exception as e:
                    log_warn(f"更新应用 {app_sub.name} 失败: {e}")

    # 覆盖 runtime/（内嵌 Python 运行时，存在即整体替换）add 261023
    remote_rt = unzipped / "runtime"
    if remote_rt.exists() and remote_rt.is_dir():
        local_rt = BASE / "runtime"
        try:
            if local_rt.exists():
                shutil.rmtree(local_rt, ignore_errors=True)
            shutil.copytree(remote_rt, local_rt)
        except Exception as e:
            return False, f"覆盖 runtime/ 失败: {e}", False

    shutil.rmtree(tmp_root, ignore_errors=True)
    config.reload_config()
    if progress_cb:
        progress_cb(96, "刷新配置")
    return True, "✅ 更新完成，版本号已实时刷新；launcher 代码需重启生效", True