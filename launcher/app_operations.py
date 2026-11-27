"""app_operations - 安装 / 卸载 / Launcher 自更新
核心函数:
do_install(aid):              安装（升级）应用到最新版本（带进度上报）
do_uninstall(aid):            卸载普通应用（受保护分组拒绝）
get_launcher_version_info():  读取本地+远端 launcher 版本，比较是否可升级
do_launcher_update():         下载远端 launcher zip → 校验 → bak → 覆盖
get_progress(aid):            查询安装进度（供 /api/install/progress 轮询）
"""
import json
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path
from . import config
from .config import BASE, APPS_DIR, log_error, log_warn, safe_print, vt, atomic_write_bytes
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
    "restart": False,
}
_update_lock = threading.Lock()


def _set_update_progress(percent, stage, done=False, ok=None, msg="", restart=False):
    with _update_lock:
        _UPDATE_STATE.update({
            "running": not done,
            "percent": max(0, min(100, int(percent))),
            "stage": stage,
            "done": done,
            "ok": ok,
            "msg": msg,
            "restart": restart,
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
                              "done": False, "ok": None, "msg": "", "restart": False})

    def _worker():
        try:
            ok, msg, restart = do_launcher_update(
                progress_cb=lambda p, s: _set_update_progress(p, s))
            _set_update_progress(100 if ok else get_launcher_update_progress()["percent"],
                                 "更新完成" if ok else "更新失败", done=True,
                                 ok=ok, msg=msg, restart=restart)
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
    """从 Repo 的 binary 字段下载 launcher.exe，并安排替换重启。"""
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
    new_exe = Path(sys.executable).parent / "launcher.new"
    try:
        new_exe.write_bytes(data)
    except OSError as e:
        return False, f"写入待更新 launcher 失败: {e}", False
    # 把远端版本信息写回本地 config.json 的 launcher 节：exe 替换后
    # 即使旧版 exe 没有烘焙版本号，UI 也能显示正确版本、不重复升级
    try:
        cfg_path = BASE / "config.json"
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            launcher = dict(cfg.get("launcher") or {})
            launcher["version"] = meta.get("version") or launcher.get("version")
            launcher["released"] = meta.get("released") or launcher.get("released")
            launcher["changelog"] = meta.get("changelog") or launcher.get("changelog")
            cfg["launcher"] = launcher
            atomic_write_bytes(
                cfg_path, json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
            )
            config.reload_config()
    except Exception as e:
        log_warn(f"更新后回写版本信息失败（不影响更新本身）: {e}")
    from . import updater
    if progress_cb:
        progress_cb(88, "准备替换并重启")
    ok, msg = updater.launch_self_update(new_exe)
    if ok:
        # 真正自动重启：updater.bat 在等本进程退出。给 HTTP 响应 1.5s 送达 UI
        # （"更新完成"提示/进度收尾）后强制退出，脚本随即替换 exe 并重新启动。
        import os as _os
        threading.Timer(1.5, lambda: _os._exit(0)).start()
        return True, f"已从 Repo 下载 launcher v{meta.get('version', '?')}，程序将自动重启", True
    return False, msg, False


def _update_dev(meta, progress_cb=None):
    """开发态：下载 zip → 校验 → 覆盖源码 → 合并 config → reload。"""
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

    # 合并 config.json（保留本地 repo/publish，用远端 launcher 节）
    cfg_path = BASE / "config.json"
    remote_cfg_p = unzipped / "config.json"
    if remote_cfg_p.exists() and cfg_path.exists():
        try:
            local_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            remote_cfg = json.loads(remote_cfg_p.read_text(encoding="utf-8"))
            merged = dict(local_cfg)
            merged["launcher"] = remote_cfg.get("launcher", local_cfg.get("launcher", {}))
            atomic_write_bytes(
                cfg_path, json.dumps(merged, ensure_ascii=False, indent=2).encode("utf-8")
            )
        except Exception as e:
            return False, f"合并 config.json 失败: {e}", False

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