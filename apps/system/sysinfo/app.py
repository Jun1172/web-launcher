"""sysinfo —— 系统信息（系统应用）
- 端口从 config.json 读取，默认 8103
- 显示：CPU 使用率、内存使用率、Python/OS 版本、已安装应用、磁盘占用
- 新增「Launcher 系统更新」section：当前/最新版本对比、Changelog、立即更新
- 跨平台：Windows 用 ctypes + wmic，Linux 读 /proc，macOS 用 vm_stat/sysctl
"""
import json
import os
import platform
import shutil
import socket
import sys
import time
import urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__file__).parent.parent.parent.parent
CONFIG_JSON = BASE / "config.json"


def load_config():
    if CONFIG_JSON.exists():
        try:
            return json.loads(CONFIG_JSON.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def get_port():
    """端口读取：优先 LAUNCHER_APP_PORT，缺失回退 app.json 的 port，均无效返回 0。"""
    env_port = os.environ.get("LAUNCHER_APP_PORT")
    if env_port:
        try: return int(env_port)
        except ValueError: pass
    j = Path(__file__).resolve().parent / "app.json"
    if j.exists():
        try: return int(json.loads(j.read_text(encoding="utf-8")).get("port", 0))
        except Exception: pass
    return 0


CONFIG = load_config()
PORT = get_port()
LAUNCHER_HOST = CONFIG.get("launcher", {}).get("host", "127.0.0.1")
LAUNCHER_PORT = CONFIG.get("launcher", {}).get("port", 8000)
# 0.0.0.0/:: 只能用于 bind，不可作为访问地址；本机服务端访问回环到 127.0.0.1
_LAN_HOST = LAUNCHER_HOST if LAUNCHER_HOST not in ("0.0.0.0", "::", "") else "127.0.0.1"
LAUNCHER_URL = f"http://{_LAN_HOST}:{LAUNCHER_PORT}"

LAUNCHER_VERSION = CONFIG.get("launcher", {}).get("version", "0.0.1")
LAUNCHER_RELEASED = CONFIG.get("launcher", {}).get("released", "")
LAUNCHER_CHANGELOG = CONFIG.get("launcher", {}).get("changelog", "")


# ── 跨平台硬件信息采集 ───────────────────────────────────
def _win_cpu_sample():
    try:
        import ctypes
        class FILETIME(ctypes.Structure):
            _fields_ = [("low", ctypes.c_uint), ("high", ctypes.c_uint)]
        def ft_to_int(ft): return (ft.high << 32) | ft.low
        k = ctypes.windll.kernel32
        idle1, kern1, user1 = FILETIME(), FILETIME(), FILETIME()
        idle2, kern2, user2 = FILETIME(), FILETIME(), FILETIME()
        k.GetSystemTimes(ctypes.byref(idle1), ctypes.byref(kern1), ctypes.byref(user1))
        time.sleep(0.3)
        k.GetSystemTimes(ctypes.byref(idle2), ctypes.byref(kern2), ctypes.byref(user2))
        i = ft_to_int(idle2) - ft_to_int(idle1)
        ke = ft_to_int(kern2) - ft_to_int(kern1)
        u = ft_to_int(user2) - ft_to_int(user1)
        total = ke + u
        return round((1 - i / total) * 100, 1) if total > 0 else 0.0
    except Exception:
        return None

def _win_mem():
    try:
        import ctypes
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return {"percent": m.dwMemoryLoad, "total": m.ullTotalPhys, "available": m.ullAvailPhys}
    except Exception:
        return None

def _linux_cpu_sample():
    try:
        def read():
            with open("/proc/stat") as f: return list(map(int, f.readline().split()[1:]))
        a = read(); time.sleep(0.3); b = read()
        total = sum(b) - sum(a); idle = b[3] - a[3]
        return round((1 - idle / total) * 100, 1) if total > 0 else 0.0
    except Exception:
        return None

def _linux_mem():
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":")
                info[k.strip()] = int(v.split()[0]) * 1024
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        return {"percent": round((1 - avail / total) * 100, 1) if total else 0, "total": total, "available": avail}
    except Exception:
        return None

def get_cpu_sample():
    s = platform.system()
    if s == "Windows": return _win_cpu_sample()
    if s == "Linux": return _linux_cpu_sample()
    return None

def get_mem():
    s = platform.system()
    if s == "Windows": return _win_mem()
    if s == "Linux": return _linux_mem()
    return None

def fmt_bytes(n):
    if n is None: return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024: return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"

def collect_static():
    return {
        "launcher_version": LAUNCHER_VERSION,
        "launcher_released": LAUNCHER_RELEASED,
        "launcher_changelog": LAUNCHER_CHANGELOG,
        "python_version": sys.version.split()[0],
        "os": f"{platform.system()} {platform.release()}",
        "os_machine": platform.machine(),
        "hostname": socket.gethostname(),
        "cpu_count": os.cpu_count() or 1,
        "processor": platform.processor() or "未知",
    }

def collect_dynamic():
    mem = get_mem(); cpu = get_cpu_sample()
    try:
        usage = shutil.disk_usage(str(BASE))
        disk = {
            "total": usage.total, "used": usage.used, "free": usage.free,
            "percent": round(usage.used / usage.total * 100, 1) if usage.total else 0,
        }
    except Exception:
        disk = None
    return {
        "cpu_percent": cpu, "mem": mem, "disk": disk,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

def scan_installed_apps():
    apps_dir = BASE / "apps"
    result = {"system": [], "user": []}
    for kind, key in (("system", "system"), ("user", "user")):
        d = apps_dir / kind
        if not d.exists(): continue
        for sub in sorted(d.iterdir()):
            if not sub.is_dir(): continue
            j = sub / "app.json"
            if not j.exists(): continue
            try:
                m = json.loads(j.read_text(encoding="utf-8"))
                result[key].append({
                    "id": m.get("id", sub.name),
                    "name": m.get("name", sub.name),
                    "version": m.get("version", "?"),
                    "icon": m.get("icon", ""),
                    "port": m.get("port"),
                    "changelog": m.get("changelog", ""),
                })
            except Exception:
                pass
    return result

def proxy_launcher_api(path):
    try:
        with urllib.request.urlopen(LAUNCHER_URL + path, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"error": str(e)}

STATIC_INFO = collect_static()

# ── 全新旗舰级毛玻璃 UI 模板 ──
HTML = r"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title data-i18n="app_title">📊 系统信息</title>
<style>
:root {
    --glass-bg: rgba(255, 255, 255, 0.05);
    --glass-bg-hover: rgba(255, 255, 255, 0.09);
    --glass-border: rgba(255, 255, 255, 0.08);
    --glass-border-hover: rgba(255, 255, 255, 0.18);
    --text-primary: #f8fafc;
    --text-secondary: #94a3b8;
    --accent: #818cf8;
    --accent-glow: rgba(129, 140, 248, 0.3);
    --success: #34d399;
    --warning: #fbbf24;
    --danger: #f87171;
}
* { margin:0; padding:0; box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
body {
    font-family: system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
    -webkit-font-smoothing: antialiased;
    color: var(--text-primary);
    background-color: #0b1120;
    background-image: 
        radial-gradient(at 0% 0%, rgba(99, 102, 241, 0.15) 0px, transparent 50%),
        radial-gradient(at 100% 0%, rgba(168, 85, 247, 0.15) 0px, transparent 50%),
        radial-gradient(at 100% 100%, rgba(236, 72, 153, 0.1) 0px, transparent 50%);
    background-attachment: fixed;
    min-height: 100vh;
    padding: 24px;
}
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 3px; }

header { display:flex; align-items:center; justify-content:space-between; margin-bottom:24px; padding:0 4px; }
header h1 { font-size:20px; font-weight:600; display:flex; align-items:center; gap:10px; letter-spacing:-0.5px; }
.btn-refresh {
    background: var(--glass-bg); border: 1px solid var(--glass-border); color: var(--text-primary);
    border-radius: 10px; padding: 8px 16px; font-size: 13px; font-weight: 500; cursor: pointer;
    display: flex; align-items: center; gap: 6px; transition: all 0.2s ease;
}
.btn-refresh:hover { background: var(--glass-bg-hover); border-color: var(--glass-border-hover); transform: translateY(-1px); }
.btn-refresh:active { transform: scale(0.96); }

/* 核心指标区 */
.metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; margin-bottom: 24px; }
.metric-card {
    background: var(--glass-bg); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border: 1px solid var(--glass-border); border-radius: 16px; padding: 20px;
    transition: all 0.3s cubic-bezier(0.34, 1.56, 0.64, 1); position: relative; overflow: hidden;
}
.metric-card::before {
    content: ''; position: absolute; top: 0; left: -100%; width: 50%; height: 100%;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.08), transparent);
    transform: skewX(-25deg); transition: left 0.5s;
}
.metric-card:hover::before { left: 150%; }
.metric-card:hover { background: var(--glass-bg-hover); border-color: var(--glass-border-hover); transform: translateY(-4px); }
.m-header { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.m-icon { font-size: 24px; }
.m-label { font-size: 12px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 1px; font-weight: 600; }
.m-value { font-size: 28px; font-weight: 700; font-variant-numeric: tabular-nums; margin-bottom: 4px; }
.m-sub { font-size: 12px; color: var(--text-secondary); margin-bottom: 12px; }
.progress-bg { height: 6px; background: rgba(255,255,255,0.08); border-radius: 3px; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 3px; transition: width 0.6s cubic-bezier(0.34, 1.56, 0.64, 1), background 0.3s; }

/* 布局网格 */
.grid-layout { display: grid; grid-template-columns: 1fr; gap: 20px; }
@media (min-width: 900px) { .grid-layout { grid-template-columns: 1.2fr 1fr; } }

/* 通用区块 */
.section {
    background: var(--glass-bg); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border: 1px solid var(--glass-border); border-radius: 18px; padding: 20px;
}
.section-title {
    font-size: 14px; font-weight: 600; color: var(--text-secondary); margin-bottom: 16px;
    display: flex; align-items: center; gap: 8px; text-transform: uppercase; letter-spacing: 0.5px;
}
.section-title .badge {
    background: rgba(255,255,255,0.1); padding: 2px 8px; border-radius: 6px; font-size: 11px; color: var(--text-primary);
}

/* 信息行 */
.info-row {
    display: flex; justify-content: space-between; align-items: center;
    padding: 10px 0; border-bottom: 1px solid rgba(255,255,255,0.05); font-size: 13px;
}
.info-row:last-child { border-bottom: none; }
.info-row .k { color: var(--text-secondary); }
.info-row .v { font-weight: 500; font-variant-numeric: tabular-nums; text-align: right; max-width: 65%; word-break: break-all; }

/* 应用列表 */
.app-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 20px; }
.app-grid:last-child { margin-bottom: 0; }
.app-item {
    display: flex; align-items: center; gap: 10px; background: rgba(255,255,255,0.03);
    border: 1px solid rgba(255,255,255,0.05); border-radius: 12px; padding: 10px 12px;
    transition: all 0.2s ease; cursor: default;
}
.app-item:hover { background: rgba(255,255,255,0.07); border-color: var(--glass-border-hover); }
.app-icon { font-size: 20px; flex-shrink: 0; }
.app-icon-image { width: 24px; height: 24px; object-fit: contain; display: block; }
.app-info { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.app-name { font-size: 13px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: flex; align-items: center; gap: 6px; }
.app-ver { font-size: 11px; color: var(--text-secondary); margin-top: 2px; }
.tag { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; flex-shrink: 0; }
.tag.sys { background: rgba(52, 211, 153, 0.15); color: var(--success); }
.tag.usr { background: rgba(129, 140, 248, 0.15); color: var(--accent); }

/* 更新区块 */
.upd-compare { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 16px; }
.upd-cell {
    background: rgba(0,0,0,0.2); border: 1px solid var(--glass-border); border-radius: 12px; padding: 14px; text-align: center;
}
.upd-cell.new-ver { border-color: rgba(248, 113, 113, 0.3); background: rgba(248, 113, 113, 0.05); }
.upd-cell .lb { font-size: 11px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 1px; margin-bottom: 6px; }
.upd-cell .vl { font-size: 20px; font-weight: 700; font-variant-numeric: tabular-nums; }
.upd-cell .sub { font-size: 11px; color: var(--text-secondary); margin-top: 4px; }

.cl-box {
    background: rgba(0,0,0,0.25); border: 1px solid var(--glass-border); border-radius: 12px;
    padding: 14px; max-height: 180px; overflow-y: auto; font-size: 12.5px; line-height: 1.7; color: var(--text-secondary);
}
.cl-box ul { padding-left: 18px; }
.cl-box .hd { font-size: 11px; color: var(--text-secondary); margin-bottom: 8px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; }

.upd-actions { display: flex; gap: 10px; margin-top: 16px; }
.btn {
    flex: 1; padding: 10px 16px; border: 0; border-radius: 10px; cursor: pointer;
    font-size: 13px; font-weight: 600; transition: all 0.2s ease; display: flex; align-items: center; justify-content: center; gap: 6px;
}
.btn:disabled { opacity: 0.5; cursor: not-allowed; transform: none !important; }
.btn-primary { background: var(--accent); color: #fff; box-shadow: 0 4px 12px var(--accent-glow); }
.btn-primary:hover:not(:disabled) { background: #6366f1; transform: translateY(-2px); box-shadow: 0 6px 16px var(--accent-glow); }
.btn-muted { background: rgba(255,255,255,0.08); color: var(--text-primary); border: 1px solid var(--glass-border); }
.btn-muted:hover:not(:disabled) { background: var(--glass-bg-hover); border-color: var(--glass-border-hover); }

.status-line {
    padding: 12px 14px; border-radius: 10px; font-size: 12.5px; line-height: 1.6; margin-top: 14px;
    border: 1px solid transparent;
}
.status-line.ok { background: rgba(52, 211, 153, 0.1); color: var(--success); border-color: rgba(52, 211, 153, 0.2); }
.status-line.warn { background: rgba(248, 113, 113, 0.1); color: var(--danger); border-color: rgba(248, 113, 113, 0.2); }
.status-line.info { background: rgba(129, 140, 248, 0.1); color: var(--accent); border-color: rgba(129, 140, 248, 0.2); }
.update-progress { margin-top:10px; }
.update-progress .up-row { display:flex; justify-content:space-between; gap:12px; font-variant-numeric:tabular-nums; }
.update-progress .up-track { height:7px; margin-top:8px; border-radius:4px; overflow:hidden; background:rgba(127,127,127,.18); }
.update-progress .up-fill { height:100%; width:0; border-radius:4px; background:linear-gradient(90deg,var(--accent),#a855f7); transition:width .25s ease; }
.update-progress .up-stage { margin-top:6px; font-size:11.5px; color:var(--text-secondary); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

/* Toast */
.__toast {
    position:fixed; left:50%; top:24px; transform:translateX(-50%); z-index:9999;
    padding:10px 20px; background: rgba(20, 25, 45, 0.9); backdrop-filter: blur(12px);
    border: 1px solid var(--glass-border); color: var(--text-primary); border-radius:12px;
    font-size:13px; font-weight:500; box-shadow: 0 12px 24px rgba(0,0,0,0.4);
    animation: fadePop 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
}
@keyframes fadePop { from { transform:translateX(-50%) translateY(-20px); opacity:0; } }
</style></head><body>

<header>
  <h1 data-i18n="app_title">📊 系统信息</h1>
  <div style="display:flex; gap:8px;">
    <button class="btn-refresh" onclick="load(true)" data-i18n="refresh">⟳ 刷新数据</button>
  </div>
</header>

<div class="metrics" id="dynMetrics"></div>

<div class="grid-layout">
  <!-- 左侧：系统信息 + 应用 -->
  <div style="display:flex; flex-direction:column; gap:20px;">
    <div class="section">
      <div class="section-title" data-i18n="sec_env">🖥️ 版本与系统环境</div>
      <div id="staticInfo"></div>
    </div>
    
    <div class="section">
      <div class="section-title"><span data-i18n="sec_sysapps">🛡️ 系统应用</span> <span class="badge" id="sysN">0</span></div>
      <div class="app-grid" id="sysApps"></div>
      
      <div class="section-title" style="margin-top:24px;"><span data-i18n="sec_usrapps">📦 用户应用</span> <span class="badge" id="usrN">0</span></div>
      <div class="app-grid" id="usrApps"></div>
    </div>
  </div>

  <!-- 右侧：Launcher 更新 -->
  <div class="section" style="height:fit-content; position:sticky; top:24px;">
    <div class="section-title" data-i18n="sec_update">🚀 Launcher 系统更新</div>
    <div class="upd-compare" id="updGrid"></div>
    <div class="cl-box">
      <div class="hd" data-i18n="remote_cl">📋 远端更新说明</div>
      <ul id="updClList" style="margin:0;"></ul>
    </div>
    <div id="updStatus"></div>
    <div class="upd-actions">
      <button class="btn btn-muted" onclick="checkLauncher()" data-i18n="check_update">🔍 检查更新</button>
      <button id="btnUpd" class="btn btn-primary" onclick="doUpdate()" disabled>⬆️ 立即更新</button>
    </div>
  </div>
</div>

<script>
const STATIC = __STATIC_JSON__;
const LAUNCHER_URL = __LAUNCHER_URL_JSON__;

// ===================== 中英文切换 =====================
const I18N = {
 zh: {
  app_title:'📊 系统信息', refresh:'⟳ 刷新数据',
  sec_env:'🖥️ 版本与系统环境', sec_sysapps:'🛡️ 系统应用', sec_usrapps:'📦 用户应用',
  sec_update:'🚀 Launcher 系统更新', remote_cl:'📋 远端更新说明',
  check_update:'🔍 检查更新', update_now:'⬆️ 立即更新', up_to_date:'已是最新版本',
  updating:'⏳ 更新中…', update_done:'更新完成', update_success:'更新成功', update_fail:'更新失败',
  no_changelog:'暂无更新说明', no_apps:'暂无应用', tag_sys:'系统', tag_usr:'用户',
  k_launcher_ver:'Launcher 版本', k_python_ver:'Python 版本', k_os:'操作系统', k_hostname:'主机名',
  k_cpu_cores:'CPU 核心', cores:'核心', k_processor:'处理器', unknown:'未知',
  m_cpu:'CPU 使用率', m_mem:'内存占用', m_disk:'磁盘空间', avail:'可用',
  cur_ver:'当前版本', new_ver:'最新版本', rel_unknown:'发布时间未知',
  cl_wait:'（等待仓库连接后加载）', cl_none_remote:'远端暂无更新说明',
  repo_fail:'⚠️ 仓库连接失败：',
  repo_fail_hint:'<br><small>请检查 config.json 中的 repo.url 或网络配置</small>',
  new_found:'🔴 检测到新版本 v{v}。<br><small>点击「立即更新」将自动备份并覆盖文件，完成后建议重启 Launcher。</small>',
  latest_msg:'✅ 当前 v{v} 已是最新版本，无需操作。',
  checking:'🔍 正在连接 Launcher 检查更新…',
  confirm_update:'确认立即更新 Launcher？\n\n更新期间会显示下载进度，完成后建议重启 Launcher。',
  prep:'正在准备更新', connecting:'正在连接仓库…',
  toast_started:'更新已开始…', toast_ok:'更新成功！', toast_fail:'更新失败',
  toast_start_fail:'更新启动失败：', err_start_fail:'无法启动更新',
  exe_hint:'📦 关闭当前程序后，运行下载好的新版 exe 即可完成升级（旧版本保留，可随时切回）',
  toast_refreshed:'数据已刷新', toast_refresh_fail:'刷新失败，请检查服务状态'
 },
 en: {
  app_title:'📊 System Info', refresh:'⟳ Refresh',
  sec_env:'🖥️ Version & System Environment', sec_sysapps:'🛡️ System Apps', sec_usrapps:'📦 User Apps',
  sec_update:'🚀 Launcher Update', remote_cl:'📋 Remote Changelog',
  check_update:'🔍 Check Update', update_now:'⬆️ Update Now', up_to_date:'Up to date',
  updating:'⏳ Updating…', update_done:'Update done', update_success:'Update succeeded', update_fail:'Update failed',
  no_changelog:'No changelog yet', no_apps:'No apps', tag_sys:'Sys', tag_usr:'User',
  k_launcher_ver:'Launcher Version', k_python_ver:'Python Version', k_os:'Operating System', k_hostname:'Hostname',
  k_cpu_cores:'CPU Cores', cores:'cores', k_processor:'Processor', unknown:'Unknown',
  m_cpu:'CPU Usage', m_mem:'Memory Usage', m_disk:'Disk Usage', avail:'free',
  cur_ver:'Current Version', new_ver:'Latest Version', rel_unknown:'Release date unknown',
  cl_wait:'(waiting for repository connection)', cl_none_remote:'No remote changelog yet',
  repo_fail:'⚠️ Repository connection failed: ',
  repo_fail_hint:'<br><small>Check repo.url in config.json or your network settings</small>',
  new_found:'🔴 New version v{v} detected.<br><small>Click "Update Now" to back up and overwrite files automatically. Restart Launcher when finished.</small>',
  latest_msg:'✅ You are on the latest version v{v}. No action needed.',
  checking:'🔍 Connecting to Launcher to check for updates…',
  confirm_update:'Update Launcher now?\n\nDownload progress will be shown during the update. Restart Launcher after it completes.',
  prep:'Preparing update', connecting:'Connecting to repository…',
  toast_started:'Update started…', toast_ok:'Update succeeded!', toast_fail:'Update failed',
  toast_start_fail:'Failed to start update: ', err_start_fail:'Unable to start update',
  exe_hint:'📦 Close this program, then run the downloaded new exe to finish the upgrade (old version is kept, you can switch back anytime)',
  toast_refreshed:'Data refreshed', toast_refresh_fail:'Refresh failed, check the service status'
 }
};
let LANG = new URLSearchParams(location.search).get('lang')||localStorage.getItem('ps_lang')||'zh';
function t(k){ return (I18N[LANG]&&I18N[LANG][k])||I18N.zh[k]||k; }
let LAST=null, UPD_BUSY=false, BTN_KEY='update_now';
function setUpdBtn(key){ BTN_KEY=key; document.getElementById('btnUpd').textContent=t(key); }
function applyLang(){
  document.querySelectorAll('[data-i18n]').forEach(e=>e.textContent=t(e.dataset.i18n));
  document.querySelectorAll('[data-i18n-ph]').forEach(e=>e.placeholder=t(e.dataset.i18nPh));
  renderStatic();
  if(LAST){ renderDyn(LAST.dynamic); renderApps(LAST.apps); }
  if(UPD && !UPD_BUSY) renderLauncherUpdate(UPD);
  else document.getElementById('btnUpd').textContent = t(BTN_KEY);
}
window.addEventListener('message', e=>{
  const d=e&&e.data;
  if(d&&d.type==='ps-lang'&&(d.lang==='zh'||d.lang==='en')){
    LANG=d.lang; try{localStorage.setItem('ps_lang',LANG);}catch(err){}
    applyLang();
  }
});

function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function iconHtml(a){
  const fallback=esc(a.icon||'📦');
  if(!a.icon_file) return fallback;
  const src=LAUNCHER_URL+'/api/app-icon?id='+encodeURIComponent(a.id);
  return `<img class="app-icon-image" src="${src}" alt="" onerror="this.style.display='none';this.nextElementSibling.style.display='inline'"><span style="display:none">${fallback}</span>`;
}
function clUL(text){
  if(!text) return '<li style="opacity:.4">'+t('no_changelog')+'</li>';
  return String(text).split('\n').map(s=>s.trim().replace(/^[-•*]\s*/,'')).filter(Boolean)
    .map(s=>'<li>'+esc(s)+'</li>').join('') || '<li style="opacity:.4">'+t('no_changelog')+'</li>';
}
function fmtBytes(n){
  if(n==null) return '—';
  const u=['B','KB','MB','GB','TB']; let i=0;
  while(Math.abs(n)>=1024 && i<u.length-1){ n/=1024; i++; }
  return n.toFixed(1)+' '+u[i];
}
function barColor(p){ return p<50 ? 'var(--success)' : p<80 ? 'var(--warning)' : 'var(--danger)'; }

function showToast(msg){
  const d=document.createElement('div'); d.className='__toast'; d.textContent=msg;
  document.body.appendChild(d);
  setTimeout(()=>{ d.style.transition='opacity 0.2s'; d.style.opacity='0'; setTimeout(()=>d.remove(), 200); }, 2500);
}

function renderStatic(launcherVersion = STATIC.launcher_version, launcherReleased = STATIC.launcher_released){
  const rows = [
    [t('k_launcher_ver'), launcherVersion + (launcherReleased ? ' · ' + launcherReleased : '')],
    [t('k_python_ver'), STATIC.python_version],
    [t('k_os'), STATIC.os + ' (' + STATIC.os_machine + ')'],
    [t('k_hostname'), STATIC.hostname],
    [t('k_cpu_cores'), STATIC.cpu_count + ' ' + t('cores')],
    [t('k_processor'), STATIC.processor === '未知' ? t('unknown') : STATIC.processor],
  ];
  document.getElementById('staticInfo').innerHTML = rows.map(r => 
    `<div class="info-row"><span class="k">${r[0]}</span><span class="v">${esc(r[1])}</span></div>`
  ).join('');
}

function renderDyn(d){
  const cpuP = d.cpu_percent; 
  const mem = d.mem || {}; 
  const disk = d.disk || {};
  
  const cards = [
    { ic:'⚡', label:t('m_cpu'), value: cpuP==null ? '—' : cpuP+'%', sub: STATIC.cpu_count+' '+t('cores'), bar: cpuP },
    { ic:'💾', label:t('m_mem'), value: mem.percent==null ? '—' : mem.percent+'%', sub: fmtBytes(mem.available)+' '+t('avail')+' / '+fmtBytes(mem.total), bar: mem.percent },
    { ic:'📀', label:t('m_disk'), value: disk.percent==null ? '—' : disk.percent+'%', sub: fmtBytes(disk.free)+' '+t('avail')+' / '+fmtBytes(disk.total), bar: disk.percent },
  ];
  
  document.getElementById('dynMetrics').innerHTML = cards.map(c => `
    <div class="metric-card">
      <div class="m-header">
        <span class="m-icon">${c.ic}</span>
        <span class="m-label">${c.label}</span>
      </div>
      <div class="m-value">${c.value}</div>
      <div class="m-sub">${c.sub}</div>
      ${c.bar != null ? `<div class="progress-bg"><div class="progress-fill" style="width:${Math.min(100, c.bar)}%; background:${barColor(c.bar)}"></div></div>` : ''}
    </div>
  `).join('');
}

function renderApps(apps){
  const renderList = (list, tagClass, tagName, boxId, nId) => {
    document.getElementById(nId).textContent = list.length;
    document.getElementById(boxId).innerHTML = list.length ? list.map(a => `
      <div class="app-item" title="${esc(a.changelog || a.name)}">
        <span class="app-icon">${iconHtml(a,'app-icon-image')}</span>
        <div class="app-info">
          <span class="app-name">${esc(a.name)} <span class="tag ${tagClass}">${tagName}</span></span>
          <span class="app-ver">v${esc(a.version || '?')}</span>
        </div>
      </div>
    `).join('') : '<div style="opacity:.4; font-size:12px; padding:8px 0;">'+t('no_apps')+'</div>';
  };
  renderList(apps.system, 'sys', t('tag_sys'), 'sysApps', 'sysN');
  renderList(apps.user, 'usr', t('tag_usr'), 'usrApps', 'usrN');
}

let UPD = null;
function renderLauncherUpdate(d){
  UPD = d || null;
  const local = d?.local || STATIC.launcher_version;
  const remote = d?.remote || '—';
  const releasedL = d?.released_local || STATIC.launcher_released || '';
  const releasedR = d?.released_remote || '—';
  const upgradable = !!(d && d.upgradable);
  const err = d?.error;
  renderStatic(local, releasedL);

  document.getElementById('updGrid').innerHTML = `
    <div class="upd-cell">
      <div class="lb">${t('cur_ver')}</div>
      <div class="vl">v${esc(local)}</div>
      <div class="sub">${esc(releasedL || t('rel_unknown'))}</div>
    </div>
    <div class="upd-cell ${upgradable ? 'new-ver' : ''}">
      <div class="lb">${t('new_ver')}</div>
      <div class="vl">${err ? '—' : ('v' + esc(remote))} ${upgradable ? '✨' : ''}</div>
      <div class="sub">${esc(releasedR)}</div>
    </div>
  `;

  document.getElementById('updClList').innerHTML = d?.changelog_remote
    ? clUL(d.changelog_remote)
    : `<li style="opacity:.4">${err ? t('cl_wait') : t('cl_none_remote')}</li>`;

  const btn = document.getElementById('btnUpd');
  btn.disabled = !upgradable;
  btn.className = 'btn ' + (upgradable ? 'btn-primary' : 'btn-muted');
  setUpdBtn(upgradable ? 'update_now' : 'up_to_date');

  const status = document.getElementById('updStatus');
  if (err) {
    status.className = 'status-line warn';
    status.innerHTML = t('repo_fail') + esc(err) + t('repo_fail_hint');
  } else if (upgradable) {
    status.className = 'status-line warn';
    status.innerHTML = t('new_found').replace('{v}', esc(remote));
  } else {
    status.className = 'status-line ok';
    status.innerHTML = t('latest_msg').replace('{v}', esc(local));
  }
}

async function checkLauncher(){
  const st = document.getElementById('updStatus');
  st.className = 'status-line info';
  st.textContent = t('checking');
  
  try {
    const r = await fetch(LAUNCHER_URL + '/api/launcher/version');
    const d = await r.json();
    renderLauncherUpdate(d);
    if(d.local){
      STATIC.launcher_version = d.local;
      STATIC.launcher_released = d.released_local || STATIC.launcher_released;
      renderStatic();
    }
  } catch(e) {
    renderLauncherUpdate({ error: e.message });
  }
}

async function doUpdate(){
  if(!confirm(t('confirm_update'))) return;

  const btn=document.getElementById('btnUpd');
  const st=document.getElementById('updStatus');
  UPD_BUSY=true;
  btn.disabled=true;
  setUpdBtn('updating');
  st.className='status-line info';
  st.innerHTML='<div class="update-progress">'
    +'<div class="up-row"><b>'+t('prep')+'</b><span id="upPct">0%</span></div>'
    +'<div class="up-track"><div class="up-fill" id="upFill"></div></div>'
    +'<div class="up-stage" id="upStage">'+t('connecting')+'</div></div>';
  showToast(t('toast_started'));

  try{
    const started=await fetch(LAUNCHER_URL+'/api/launcher/update').then(r=>r.json());
    if(!started.ok){ throw new Error(started.msg||t('err_start_fail')); }
    const timer=setInterval(async()=>{
      try{
        const p=await fetch(LAUNCHER_URL+'/api/launcher/update/progress').then(r=>r.json());
        const pct=Math.max(0,Math.min(100,Number(p.percent)||0));
        const fill=document.getElementById('upFill');
        const pctEl=document.getElementById('upPct');
        const stage=document.getElementById('upStage');
        if(fill)fill.style.width=pct+'%';
        if(pctEl)pctEl.textContent=pct+'%';
        if(stage)stage.textContent=p.stage||'';
        if(p.done){
          clearInterval(timer);
          if(p.ok){
            st.className='status-line ok';
            st.innerHTML='✅ '+esc(p.msg||t('update_success'))+'<br><b style="color:var(--warning);margin-top:6px;display:inline-block">'+t('exe_hint')+'</b>';
            setUpdBtn('update_done');
            showToast(t('toast_ok'));
          }else{
            st.className='status-line warn';
            st.innerHTML='❌ '+esc(p.msg||t('update_fail'));
            btn.disabled=false; setUpdBtn('update_now');
            showToast(t('toast_fail'));
          }
        }
      }catch(e){ console.error(e); }
    },400);
  }catch(e){
    st.className='status-line warn';
    st.textContent='❌ '+e.message;
    btn.disabled=false; setUpdBtn('update_now');
    showToast(t('toast_start_fail')+e.message);
  }
}

async function load(showToastMsg = false){
  try {
    const r = await fetch('/api/info');
    const d = await r.json();
    LAST = d;
    renderDyn(d.dynamic);
    renderApps(d.apps);
    if(showToastMsg) showToast(t('toast_refreshed'));
  } catch(e) {
    console.error(e);
    if(showToastMsg) showToast(t('toast_refresh_fail'));
  }
}

// 初始化
renderStatic();
applyLang();
load();
checkLauncher();
setInterval(load, 5000); // 5秒轮询一次动态数据，降低频率减轻负担
</script></body></html>"""


def render_page():
    static_js = json.dumps(STATIC_INFO, ensure_ascii=False)
    # 前端优先取 referrer origin，其次 location.hostname + launcher 端口，最后回退配置值
    launcher_url_js = (
        "(function(){"
        "try{if(document.referrer){var u=new URL(document.referrer);if(u.origin)return u.origin;}}catch(e){}"
        f"try{{if(location.hostname)return location.protocol+'//'+location.hostname+':{LAUNCHER_PORT}';}}catch(e){{}}"
        f"return {json.dumps(LAUNCHER_URL, ensure_ascii=False)};"
        "})()"
    )
    out = HTML.replace("__STATIC_JSON__", static_js, 1)
    out = out.replace("__LAUNCHER_URL_JSON__", launcher_url_js, 1)
    return out


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/info":
            data = {
                "static": STATIC_INFO,
                "dynamic": collect_dynamic(),
                "apps": scan_installed_apps(),
            }
            b = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json;charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b)
            return
        if u.path == "/api/launcher-version":
            self.send_response(200)
            self.send_header("Content-Type", "application/json;charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps(proxy_launcher_api("/api/launcher/version"), ensure_ascii=False).encode("utf-8"))
            return
            
        self.send_response(200)
        self.send_header("Content-Type", "text/html;charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(render_page().encode("utf-8"))

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"sysinfo → http://127.0.0.1:{PORT}  (Launcher v{LAUNCHER_VERSION})")
    ThreadingHTTPServer((os.environ.get("APP_HOST", "127.0.0.1"), PORT), H).serve_forever()