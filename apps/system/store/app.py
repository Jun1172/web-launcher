import os
import json, os
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

BASE = Path(__file__).parent.parent.parent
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
LAUNCHER_HOST = CONFIG.get("launcher", {}).get("host", "127.0.0.1")
LAUNCHER_PORT = CONFIG.get("launcher", {}).get("port", 8000)
PORT = get_port()
# 0.0.0.0/:: 只能用于 bind，不可作为访问地址；本机服务端访问回环到 127.0.0.1
_LAN_HOST = LAUNCHER_HOST if LAUNCHER_HOST not in ("0.0.0.0", "::", "") else "127.0.0.1"
LAUNCHER_URL = f"http://{_LAN_HOST}:{LAUNCHER_PORT}"

# ── 旗舰级毛玻璃 UI 模板 ──
HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>🛒 应用商店</title>
<style>
:root {
    --glass-bg: rgba(255, 255, 255, 0.05);
    --glass-bg-hover: rgba(255, 255, 255, 0.1);
    --glass-border: rgba(255, 255, 255, 0.08);
    --glass-border-hover: rgba(255, 255, 255, 0.2);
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
        radial-gradient(at 0% 0%, rgba(99, 102, 241, 0.2) 0px, transparent 50%),
        radial-gradient(at 100% 0%, rgba(168, 85, 247, 0.15) 0px, transparent 50%),
        radial-gradient(at 100% 100%, rgba(236, 72, 153, 0.15) 0px, transparent 50%);
    background-attachment: fixed;
    min-height: 100vh;
    padding: 24px;
}
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 3px; }

/* ── 头部与搜索 ── */
.header { display:flex; flex-direction:column; gap:16px; margin-bottom:24px; }
.header-top { display:flex; justify-content:space-between; align-items:center; padding:0 4px; }
.header-actions { display:flex; gap:8px; align-items:center; }
.header h1 { font-size:22px; font-weight:700; letter-spacing:-0.5px; display:flex; align-items:center; gap:10px; }
.header .sub { font-size:13px; color:var(--text-secondary); margin-top:4px; }

.refresh-btn {
    background: var(--glass-bg); border: 1px solid var(--glass-border); color: var(--text-primary);
    border-radius: 10px; padding: 8px 14px; font-size: 13px; font-weight: 500; cursor: pointer;
    display: flex; align-items: center; gap: 6px; transition: all 0.2s ease;
}
.refresh-btn:hover { background: var(--glass-bg-hover); border-color: var(--glass-border-hover); transform: translateY(-1px); }

.search-box { position: relative; }
.search-box::before {
    content: '🔍'; position: absolute; left: 14px; top: 50%; transform: translateY(-50%);
    font-size: 14px; opacity: 0.5; pointer-events: none;
}
.search {
    width: 100%; padding: 12px 16px 12px 40px;
    background: var(--glass-bg); border: 1px solid var(--glass-border);
    border-radius: 14px; color: var(--text-primary); font-size: 14px;
    outline: none; transition: all 0.2s ease;
}
.search::placeholder { color: var(--text-secondary); }
.search:focus { background: rgba(255,255,255,0.08); border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }
.group-filter { display:flex; align-items:center; gap:10px; margin-top:12px; }
.group-filter label { color:var(--text-secondary); font-size:13px; white-space:nowrap; }
.group-filter select { flex:1; max-width:260px; padding:10px 12px; border-radius:10px;
  background:var(--glass-bg); border:1px solid var(--glass-border); color:var(--text-primary);
  font-size:13px; outline:none; color-scheme:dark; }
.group-filter select option { background:#172033; color:#f8fafc; }

/* ── Tabs 分段控制器 ── */
.tabs {
    display: flex; gap: 4px; background: rgba(0,0,0,0.2); border: 1px solid var(--glass-border);
    border-radius: 14px; padding: 4px; margin-bottom: 20px; width: fit-content;
}
.tab {
    padding: 8px 16px; border-radius: 10px; font-size: 13px; font-weight: 500;
    color: var(--text-secondary); cursor: pointer; transition: all 0.25s ease;
    display: flex; align-items: center; gap: 6px;
}
.tab:hover { color: var(--text-primary); background: rgba(255,255,255,0.05); }
.tab.active { background: var(--glass-bg-hover); color: var(--text-primary); font-weight: 600; box-shadow: 0 2px 8px rgba(0,0,0,0.2); }
.tab .count {
    background: rgba(255,255,255,0.1); padding: 1px 7px; border-radius: 8px; font-size: 11px; font-weight: 600;
}
.tab.active .count { background: var(--accent); color: #fff; }

/* ── 应用列表与卡片 ── */
.app-list { display:flex; flex-direction:column; gap:12px; }
.app-card {
    display: flex; align-items: center; gap: 16px; padding: 16px;
    background: var(--glass-bg); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border: 1px solid var(--glass-border); border-radius: 18px;
    transition: all 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
    position: relative; overflow: hidden;
}
.app-card::before {
    content: ''; position: absolute; top: 0; left: -100%; width: 50%; height: 100%;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.08), transparent);
    transform: skewX(-25deg); transition: left 0.5s;
}
.app-card:hover::before { left: 150%; }
.app-card:hover { background: var(--glass-bg-hover); border-color: var(--glass-border-hover); transform: translateY(-3px); box-shadow: 0 12px 24px rgba(0,0,0,0.2); }

.app-icon {
    width: 56px; height: 56px; border-radius: 16px; display: flex; align-items: center; justify-content: center;
    font-size: 28px; flex-shrink: 0;
    border: 1px solid rgba(255,255,255,0.1);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.1);
}
.app-icon-image { width:72%; height:72%; object-fit:contain; display:block; }
.app-info { flex: 1; min-width: 0; }
.app-name { font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.app-tag {
    font-size: 10px; padding: 2px 8px; border-radius: 6px; font-weight: 600;
    background: rgba(52, 211, 153, 0.15); color: var(--success); border: 1px solid rgba(52, 211, 153, 0.2);
}
.app-desc {
    font-size: 12.5px; color: var(--text-secondary); line-height: 1.5;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.app-meta { font-size: 11.5px; color: var(--text-secondary); margin-top: 6px; opacity: 0.7; font-variant-numeric: tabular-nums; }
.app-meta .ver-up { color: var(--warning); font-weight: 600; }
.app-cl {
    font-size: 11.5px; color: var(--text-secondary); margin-top: 6px; line-height: 1.6;
    white-space: pre-line; display: -webkit-box; -webkit-line-clamp: 3;
    -webkit-box-orient: vertical; overflow: hidden;
}
.app-cl .cl-lb { color: var(--warning); font-weight: 600; margin-right: 6px; white-space: nowrap; }

.app-actions { flex-shrink: 0; display: flex; gap: 8px; align-items: center; }
.btn {
    padding: 8px 16px; border: 0; border-radius: 10px; font-size: 12.5px; font-weight: 600;
    cursor: pointer; transition: all 0.2s ease; display: flex; align-items: center; gap: 4px;
}
.btn:active { transform: scale(0.95); }
.btn-install { background: var(--accent); color: #fff; box-shadow: 0 4px 12px var(--accent-glow); }
.btn-install:hover { background: #6366f1; transform: translateY(-1px); }
.btn-upgrade { background: var(--warning); color: #0f172a; }
.btn-upgrade:hover { background: #f59e0b; transform: translateY(-1px); }
.btn-uninstall { background: rgba(248, 113, 113, 0.15); color: var(--danger); border: 1px solid rgba(248, 113, 113, 0.2); }
.btn-uninstall:hover { background: rgba(248, 113, 113, 0.25); }
.btn-disabled { background: rgba(255,255,255,0.05); color: var(--text-secondary); cursor: not-allowed; border: 1px solid var(--glass-border); }
.btn-system { background: rgba(52, 211, 153, 0.1); color: var(--success); border: 1px solid rgba(52, 211, 153, 0.2); cursor: default; }
.btn-info {
    background: rgba(255,255,255,0.05); color: var(--text-primary); border: 1px solid var(--glass-border);
    border-radius: 10px; padding: 8px 12px; font-size: 13px;
}
.btn-info:hover { background: var(--glass-bg-hover); border-color: var(--glass-border-hover); }
.btn:disabled { pointer-events: none; opacity: 0.6; }

/* ── 空状态与错误 ── */
.empty, .error { text-align: center; padding: 60px 20px; border-radius: 18px; margin-top: 20px; }
.empty { background: var(--glass-bg); border: 1px dashed var(--glass-border); color: var(--text-secondary); }
.empty-icon { font-size: 48px; margin-bottom: 12px; opacity: 0.4; }
.error { background: rgba(248, 113, 113, 0.1); border: 1px solid rgba(248, 113, 113, 0.2); color: var(--danger); }

/* ── 弹窗 (Modal) ── */
.modalMask {
    position: fixed; inset: 0; z-index: 999; background: rgba(0,0,0,0.6);
    backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
    display: none; align-items: center; justify-content: center; padding: 24px;
    animation: fade .2s ease;
}
.modalMask.show { display: flex; }
@keyframes fade { from { opacity: 0; } }

.modal {
    width: min(600px, 92vw); max-height: 85vh;
    background: rgba(20, 25, 45, 0.85); backdrop-filter: blur(30px); -webkit-backdrop-filter: blur(30px);
    border: 1px solid var(--glass-border); border-radius: 22px;
    padding: 24px; display: flex; flex-direction: column; gap: 18px;
    box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5), inset 0 1px 0 rgba(255,255,255,0.08);
    animation: pop .3s cubic-bezier(0.34, 1.56, 0.64, 1);
}
@keyframes pop { from { transform: scale(0.95) translateY(10px); opacity: 0; } }

.modalHead { display: flex; align-items: flex-start; gap: 16px; }
.modalHead .bigIcon {
    width: 64px; height: 64px; border-radius: 18px; font-size: 32px;
    display: flex; align-items: center; justify-content: center; flex-shrink: 0;
    border: 1px solid rgba(255,255,255,0.1); box-shadow: inset 0 1px 0 rgba(255,255,255,0.1);
}
.modalHead .titleRow { flex: 1; min-width: 0; }
.modalHead h2 { font-size: 18px; font-weight: 600; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.modalHead .metaTop { font-size: 12.5px; color: var(--text-secondary); margin-top: 4px; }
.modalHead .x {
    background: transparent; border: 0; color: var(--text-secondary); font-size: 24px; cursor: pointer;
    padding: 4px; border-radius: 8px; line-height: 1; transition: all 0.2s;
}
.modalHead .x:hover { background: rgba(255,255,255,0.1); color: var(--text-primary); }

.verGrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; }
.verCell {
    background: rgba(0,0,0,0.2); border: 1px solid var(--glass-border); border-radius: 12px; padding: 12px;
}
.verCell .lb { font-size: 10px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 1px; margin-bottom: 4px; font-weight: 600; }
.verCell .vl { font-size: 15px; font-weight: 600; font-variant-numeric: tabular-nums; }
.verCell .sub { font-size: 11px; color: var(--text-secondary); margin-top: 4px; }

.sectionBox {
    background: rgba(0,0,0,0.2); border: 1px solid var(--glass-border); border-radius: 12px; padding: 14px;
}
.sectionBox h4 { font-size: 12px; font-weight: 600; color: var(--text-secondary); margin-bottom: 10px; text-transform: uppercase; letter-spacing: 0.5px; }
.clArea { max-height: 180px; overflow-y: auto; font-size: 12.5px; line-height: 1.8; color: var(--text-secondary); }
.clArea ul { padding-left: 18px; }

.modalFoot { display: flex; justify-content: flex-end; gap: 10px; margin-top: auto; padding-top: 10px; }
.btnGhost {
    background: rgba(255,255,255,0.08); color: var(--text-primary); border: 1px solid var(--glass-border);
    padding: 9px 18px; border-radius: 10px; font-size: 13px; cursor: pointer; font-weight: 600; transition: all 0.2s;
}
.btnGhost:hover { background: var(--glass-bg-hover); border-color: var(--glass-border-hover); }

/* ── 确认对话框特化 ── */
.confirm-modal { width: min(400px, 90vw); }
.confirm-modal h2 { font-size: 17px; }
.confirm-modal .msg { font-size: 13.5px; line-height: 1.7; color: var(--text-secondary); white-space: pre-line; margin: 8px 0; }
.btnPri {
    background: var(--danger); color: #fff; border: 0; padding: 9px 20px; border-radius: 10px;
    font-size: 13px; cursor: pointer; font-weight: 600; transition: all 0.2s;
}
.btnPri:hover { background: #ef4444; transform: translateY(-1px); box-shadow: 0 4px 12px rgba(248, 113, 113, 0.3); }

/* ── 全局 Loading（纯文字）/ 安装进度条（带 bar）── */
.__busy {
    position: fixed; left: 50%; top: 24px; transform: translateX(-50%);
    padding: 10px 20px; background: var(--accent); color: #fff; border-radius: 12px;
    font-size: 13px; font-weight: 600; z-index: 9999;
    box-shadow: 0 8px 24px var(--accent-glow); animation: pop .3s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.__busy.with-bar {
    background: rgba(20, 25, 45, 0.92); border: 1px solid var(--glass-border);
    border-radius: 14px; min-width: 320px; padding: 12px 16px;
    backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
}
.__busy .b-label { display: flex; justify-content: space-between; align-items: center; gap: 14px; }
.__busy .b-pct { font-variant-numeric: tabular-nums; color: var(--accent); }
.__busy .b-track {
    height: 6px; border-radius: 3px; background: rgba(255,255,255,0.1);
    margin-top: 9px; overflow: hidden;
}
.__busy .b-fill {
    height: 100%; width: 0%; border-radius: 3px;
    background: linear-gradient(90deg, var(--accent), #a855f7);
    transition: width 0.3s ease;
}
.__busy .b-stage {
    font-size: 11.5px; font-weight: 400; color: var(--text-secondary);
    margin-top: 6px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
</style>
</head>
<body>

<div class="header">
  <div class="header-top">
    <div>
      <h1>🛒 应用商店</h1>
      <div class="sub" id="sub">正在加载…</div>
    </div>
    <div class="header-actions">
      <button class="refresh-btn" data-i18n="passkey" onclick="openCodeModal()">🔒 口令</button>
      <button class="refresh-btn" data-i18n="refresh" onclick="loadData()">⟳ 刷新</button>
    </div>
  </div>
  
  <div class="tabs">
    <div class="tab active" data-tab="all" onclick="switchTab('all')"><span data-i18n="tabAll">全部</span> <span class="count" id="cntAll">0</span></div>
    <div class="tab" data-tab="installed" onclick="switchTab('installed')"><span data-i18n="tabInstalled">已安装</span> <span class="count" id="cntInstalled">0</span></div>
    <div class="tab" data-tab="updates" onclick="switchTab('updates')"><span data-i18n="tabUpdates">可更新</span> <span class="count" id="cntUpdates">0</span></div>
  </div>

  <div class="search-box">
    <input class="search" id="search" data-i18n-ph="searchPh" placeholder="搜索应用名称或描述…" oninput="filterApps()">
  </div>
  <div class="group-filter">
    <label for="groupFilter" data-i18n="groupLbl">应用分组</label>
    <select id="groupFilter" onchange="filterGroup()">
      <option value="all">全部分组</option>
    </select>
  </div>
</div>

<div class="app-list" id="list"></div>

<!-- 确认弹窗 -->
<div class="modalMask" id="confirmMask" role="dialog">
  <div class="modal confirm-modal">
    <div class="modalHead" style="margin-bottom: 8px;">
      <h2 id="confirmTitle" style="margin:0;">确认操作</h2>
    </div>
    <div class="msg" id="confirmMsg"></div>
    <div class="modalFoot">
      <button class="btnGhost" id="confirmCancel" data-i18n="cancel">取消</button>
      <button class="btnPri" id="confirmOk" data-i18n="confirmOk">确认执行</button>
    </div>
  </div>
</div>

<!-- 口令解锁弹窗 -->
<div class="modalMask" id="codeMask" role="dialog">
  <div class="modal confirm-modal" style="width:min(460px,92vw)">
    <div class="modalHead" style="margin-bottom: 8px;">
      <h2 style="margin:0;" data-i18n="codeTitle">🔒 分组口令</h2>
      <button class="x" onclick="closeCodeModal()" aria-label="关闭">×</button>
    </div>
    <div class="msg" style="font-size:12.5px;color:var(--text-secondary);line-height:1.7" data-i18n="codeMsg">
      输入分组口令解锁私有应用（例如公司内部分组）。口令只保存在本机。
    </div>
    <div style="display:flex;gap:8px">
      <input class="search" id="codeInput" data-i18n-ph="codePh" placeholder="粘贴口令…" style="padding:10px 14px" onkeydown="if(event.key==='Enter')addCode()">
      <button class="btn btn-install" onclick="addCode()" style="flex-shrink:0" data-i18n="unlock">解锁</button>
    </div>
    <div class="sectionBox">
      <h4 data-i18n="savedCodes">🗝 已保存的口令</h4>
      <div id="codeList" style="font-size:12.5px;color:var(--text-secondary)">加载中…</div>
    </div>
  </div>
</div>

<!-- 详情弹窗 -->
<div class="modalMask" id="detailMask" role="dialog">
  <div class="modal" id="detailBox">
    <div class="modalHead">
      <div class="bigIcon" id="dIcon">📦</div>
      <div class="titleRow">
        <h2 id="dName">应用名称<span class="app-tag" id="dTag" style="display:none">系统</span></h2>
        <div class="metaTop" id="dMeta">版本信息…</div>
      </div>
      <button class="x" onclick="closeDetail()" aria-label="关闭">×</button>
    </div>
    <div class="verGrid" id="dVerGrid"></div>
    <div class="sectionBox" id="dDescBox">
      <h4 data-i18n="descTitle">📝 应用描述</h4>
      <div class="clArea" id="dDesc" style="max-height:220px"></div>
    </div>
    <div class="sectionBox">
      <h4 data-i18n="clTitle">📋 更新说明 (Changelog)</h4>
      <div class="clArea"><ul id="dChangelog"></ul></div>
    </div>
    <div class="modalFoot">
      <button class="btnGhost" onclick="closeDetail()" data-i18n="close">关闭</button>
    </div>
  </div>
</div>

<script>
const LAUNCHER_URL = window.LAUNCHER_URL || '';
let repoApps=[], installedApps=[], currentTab='all', searchQuery='', groupQuery='all';

/* ── i18n：?lang= 优先，其次 localStorage，默认中文 ── */
const I18N = {
zh:{
passkey:'🔒 口令', refresh:'⟳ 刷新',
tabAll:'全部', tabInstalled:'已安装', tabUpdates:'可更新',
searchPh:'搜索应用名称或描述…', groupLbl:'应用分组', groupAll:'全部分组', unclassified:'未分类',
loadingSub:'正在连接 Launcher 获取数据…',
subLine:'共 {n} 个应用 · 已安装 {m} 个', unlockedPart:' · 🔒 已解锁: {g}',
emptyAll:'还没有应用，去发布第一个吧 🚀', emptyInstalled:'没有安装任何应用',
emptyUpdates:'所有应用都是最新的 ✨', emptyFilter:'未找到匹配的应用',
sysTag:'系统', noDesc:'暂无详细描述', noCl:'暂无更新说明', authorLbl:'作者',
curVer:'当前版本', latestVer:'最新版本', authorCell:'作者', devSub:'开发者', noAuthor:'未标注',
typeCell:'应用类型', sysType:'🛡️ 系统', userType:'📦 用户',
onDevice:'已在设备中', notInstalled:'尚未安装', notInstalledV:'未安装', sizeCell:'包体大小',
descTitle:'📝 应用描述', clTitle:'📋 更新说明 (Changelog)', close:'关闭',
install:'⬇ 安装', upgrade:'⬆ 升级', uninstall:'✕ 卸载',
sysBtn:'✓ 系统应用', installedBtn:'✓ 已安装', detailTip:'查看详情',
newTag:'🆕 更新内容',
codeTitle:'🔒 分组口令',
codeMsg:'输入分组口令解锁私有应用（例如公司内部分组）。口令只保存在本机。',
codePh:'粘贴口令…', unlock:'解锁', savedCodes:'🗝 已保存的口令',
noCodes:'还没有保存的口令', unlockedLbl:'已解锁', deadLbl:'已失效',
noGroupLbl:'未解锁任何分组', del:'删除', readFail:'读取失败: ',
cancel:'取消', confirmOk:'确认执行',
confirmUninstall:'确认卸载',
uninstallMsg:'确认卸载「{name}」吗？\n\n• 运行中的进程将被关闭\n• 应用目录及数据将被永久删除',
installing:'安装中', upgrading:'升级中', uninstalling:'卸载中…',
verifying:'验证口令…', deleting:'删除口令…', done:'完成',
opFail:'操作失败：', reqFail:'请求失败：', uninstallFail:'卸载失败：',
loadFail:'加载失败：{e}<br>请确认 Launcher 正在运行', repoErr:'连不上仓库：',
storeUpgraded:'✅ 应用商店升级完成，页面将刷新以载入新版本',
unlockOk:'✅ 解锁成功: ', unlockFail:'口令未解锁任何分组',
},
en:{
passkey:'🔒 Passkey', refresh:'⟳ Refresh',
tabAll:'All', tabInstalled:'Installed', tabUpdates:'Updates',
searchPh:'Search apps or descriptions…', groupLbl:'Group', groupAll:'All groups', unclassified:'Uncategorized',
loadingSub:'Connecting to Launcher…',
subLine:'{n} apps · {m} installed', unlockedPart:' · 🔒 Unlocked: {g}',
emptyAll:'No apps yet — publish the first one 🚀', emptyInstalled:'No apps installed',
emptyUpdates:'Everything is up to date ✨', emptyFilter:'No matching apps',
sysTag:'System', noDesc:'No description', noCl:'No changelog', authorLbl:'Author',
curVer:'Installed', latestVer:'Latest', authorCell:'Author', devSub:'Developer', noAuthor:'—',
typeCell:'Type', sysType:'🛡️ System', userType:'📦 User',
onDevice:'On device', notInstalled:'Not installed', notInstalledV:'Not installed', sizeCell:'Size',
descTitle:'📝 Description', clTitle:'📋 Changelog', close:'Close',
install:'⬇ Install', upgrade:'⬆ Update', uninstall:'✕ Uninstall',
sysBtn:'✓ System', installedBtn:'✓ Installed', detailTip:'View details',
newTag:"🆕 What's new",
codeTitle:'🔒 Group Passkey',
codeMsg:'Enter a group passkey to unlock private apps (e.g. company-internal groups). The passkey is stored locally only.',
codePh:'Paste passkey…', unlock:'Unlock', savedCodes:'🗝 Saved passkeys',
noCodes:'No saved passkeys', unlockedLbl:'Unlocked', deadLbl:'Expired',
noGroupLbl:'Unlocks no groups', del:'Delete', readFail:'Read failed: ',
cancel:'Cancel', confirmOk:'Confirm',
confirmUninstall:'Confirm Uninstall',
uninstallMsg:'Uninstall "{name}"?\n\n• Running processes will be killed\n• App directory and data will be permanently deleted',
installing:'Installing', upgrading:'Updating', uninstalling:'Uninstalling…',
verifying:'Verifying…', deleting:'Deleting…', done:'Done',
opFail:'Operation failed: ', reqFail:'Request failed: ', uninstallFail:'Uninstall failed: ',
loadFail:'Load failed: {e}<br>Make sure the Launcher is running', repoErr:'Cannot reach repo: ',
storeUpgraded:'✅ Store updated — reloading to load the new version',
unlockOk:'✅ Unlocked: ', unlockFail:'Passkey unlocks no groups',
}};
let LANG = new URLSearchParams(location.search).get('lang') || localStorage.getItem('ps_lang') || 'zh';
if(LANG !== 'en') LANG = 'zh';
function t(k){ return (I18N[LANG] && I18N[LANG][k]) || I18N.zh[k] || k; }
function applyLang(){
  document.querySelectorAll('[data-i18n]').forEach(e => e.textContent = t(e.dataset.i18n));
  document.querySelectorAll('[data-i18n-ph]').forEach(e => e.placeholder = t(e.dataset.i18nPh));
}
window.addEventListener('message', e=>{
  const d=e&&e.data;
  if(d&&d.type==='ps-lang'&&(d.lang==='zh'||d.lang==='en')){
    LANG=d.lang; try{localStorage.setItem('ps_lang',LANG);}catch(err){}
    applyLang(); renderSub(); updateGroups(); render();
  }
});
/* 应用名：英文模式下优先 name_en */
function dispName(a){ return (LANG === 'en' && a.name_en) ? a.name_en : a.name; }
/* 双语描述：description {zh,en} 按当前语言取，缺失时回退 changelog */
function descOf(a){
  const d = a.description;
  let s = d && typeof d === 'object' ? (d[LANG] || d.zh || d.en || '') : (d || '');
  s = String(s || '').trim();
  return s || String(a.changelog || '').trim() || t('noDesc');
}

async function api(path){
  const r = await fetch(LAUNCHER_URL + path);
  return r.json();
}

/* ── 工具函数 ── */
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function iconHtml(a, cls){
  const fallback=esc(a.icon||'📦');
  if(!a.icon_file) return fallback;
  const c=cls||'app-icon-image';
  const src=(window.LAUNCHER_URL||'')+'/api/app-icon?id='+encodeURIComponent(a.id);
  return `<img class="${c}" src="${src}" alt="" draggable="false" onerror="this.style.display='none';this.nextElementSibling.style.display='inline'"><span class="${c}-fallback" style="display:none">${fallback}</span>`;
}
function clUL(text){
  if(!text) return '<li style="opacity:.4">'+t('noCl')+'</li>';
  return String(text).split('\n').map(s=>s.trim().replace(/^[-•*]\s*/,'')).filter(Boolean)
    .map(s=>'<li>'+esc(s)+'</li>').join('') || '<li style="opacity:.4">'+t('noCl')+'</li>';
}
function fmtTime(s){if(!s) return '—'; return s.replace('T',' ').slice(0,16);}
function fmtSize(n){if(!n) return ''; return n<1024?(n+' B'):(n/1024).toFixed(1)+' KB';}

function setBusy(msg, withBar){
  document.querySelectorAll('button').forEach(b => b.disabled = true);
  if(document.getElementById('__busy')) return;
  const label = document.createElement('div');
  label.id = '__busy';            // id 供 getElementById 查找/移除
  label.className = '__busy' + (withBar ? ' with-bar' : '');  // class 供 CSS 选择器匹配
  if(withBar){
    label.innerHTML = `<div class="b-label"><span id="__busyMsg"></span><span class="b-pct" id="__busyPct"></span></div>` +
      `<div class="b-track"><div class="b-fill" id="__busyFill"></div></div>` +
      `<div class="b-stage" id="__busyStage"></div>`;
    label.querySelector('#__busyMsg').textContent = msg;
  } else {
    label.textContent = msg;
  }
  document.body.appendChild(label);
}
function updateBusy(percent, stage){
  const fill = document.getElementById('__busyFill');
  if(fill) fill.style.width = percent + '%';
  const pct = document.getElementById('__busyPct');
  if(pct) pct.textContent = percent > 0 ? percent + '%' : '';
  const st = document.getElementById('__busyStage');
  if(st) st.textContent = stage || '';
}
function clearBusy(){
  document.querySelectorAll('button').forEach(b => b.disabled = false);
  document.getElementById('__busy')?.remove();
}

/* 安装/升级：发出请求后轮询进度，期间进度条实时更新 */
async function installWithProgress(id, action){
  setBusy(action === 'upgrade' ? t('upgrading') : t('installing'), true);
  const installReq = api('/api/install?id=' + encodeURIComponent(id));
  const timer = setInterval(async () => {
    try{
      const p = await api('/api/install/progress?id=' + encodeURIComponent(id));
      if(p && typeof p.percent === 'number') updateBusy(p.percent, p.stage);
    }catch(_){/* 轮询失败不影响主流程 */}
  }, 400);
  try{
    const r = await installReq;
    if(r.ok) updateBusy(100, t('done'));
    return r;
  } finally {
    clearInterval(timer);
  }
}

function showConfirm(title, msg){
  return new Promise(resolve => {
    document.getElementById('confirmTitle').textContent = title;
    document.getElementById('confirmMsg').textContent = msg;
    const mask = document.getElementById('confirmMask');
    mask.classList.add('show');
    const ok = document.getElementById('confirmOk');
    const cancel = document.getElementById('confirmCancel');
    const cleanup = (result) => {
      mask.classList.remove('show');
      ok.onclick = null; cancel.onclick = null;
      resolve(result);
    };
    ok.onclick = () => cleanup(true);
    cancel.onclick = () => cleanup(false);
  });
}

/* ── 分组口令管理 ── */
function maskCode(c){ c=String(c); return c.length<=8 ? '••••' : c.slice(0,4)+'••••'+c.slice(-4); }
function openCodeModal(){
  document.getElementById('codeMask').classList.add('show');
  loadCodes();
}
function closeCodeModal(){ document.getElementById('codeMask').classList.remove('show'); }
async function loadCodes(){
  const box = document.getElementById('codeList');
  try{
    const r = await api('/api/store/codes');
    if(!r.codes || !r.codes.length){ box.innerHTML = t('noCodes'); return; }
    box.innerHTML = r.codes.map(c => {
      const gs = (r.unlocked && r.unlocked[c] || []);
      const dead = (r.dead || []).includes(c);
      const badge = gs.length
        ? `<span style="color:var(--success)">${t('unlockedLbl')}: ${gs.map(esc).join('、')}</span>`
        : (dead ? `<span style="color:var(--danger)">${t('deadLbl')}</span>` : `<span style="opacity:.6">${t('noGroupLbl')}</span>`);
      return `<div style="display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid var(--glass-border)">
        <code style="flex:1">${esc(maskCode(c))}</code>${badge}
        <button class="btn btn-uninstall" style="padding:4px 10px" onclick="removeCode('${esc(c)}')">${t('del')}</button>
      </div>`;
    }).join('');
  }catch(e){ box.textContent = t('readFail') + e.message; }
}
async function addCode(){
  const input = document.getElementById('codeInput');
  const code = input.value.trim();
  if(!code){ input.focus(); return; }
  setBusy(t('verifying'));
  try{
    const r = await fetch(LAUNCHER_URL + '/api/store/codes', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({action:'add', code})
    }).then(x => x.json());
    clearBusy();
    input.value = '';
    if(r.groups && r.groups.length){
      alert(t('unlockOk') + r.groups.join('、'));
      closeCodeModal();
      loadData();
    } else {
      alert(r.msg || t('unlockFail'));
      loadCodes();
    }
  }catch(e){ clearBusy(); alert(t('reqFail') + e.message); }
}
async function removeCode(code){
  setBusy(t('deleting'));
  try{
    await fetch(LAUNCHER_URL + '/api/store/codes', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({action:'remove', code})
    }).then(x => x.json());
  }catch(e){/* 忽略 */}
  clearBusy();
  loadCodes();
  loadData();
}

/* ── 主数据加载 ── */
let SUB = null;
function renderSub(){
  if(!SUB) return;
  document.getElementById('sub').textContent = t('subLine').replace('{n}', SUB.n).replace('{m}', SUB.m)
    + (SUB.g.length ? t('unlockedPart').replace('{g}', SUB.g.join('、')) : '');
}
async function loadData(){
  document.getElementById('sub').textContent = t('loadingSub');
  try{
    const [repo, apps] = await Promise.all([api('/api/repo'), api('/api/apps')]);
    if(repo.error){ showError(t('repoErr') + repo.error); return; }
    
    installedApps = apps;
    repoApps = repo.apps.map(m => {
      const local = apps.find(a => a.id === m.id);
      const system = !!(local && local.system);
      return {
        ...m,
        installed: !!local,
        system,
        upgradable: !!local && compareVer(m.version, local.version) > 0,
        icon_file: local ? local.icon_file : m.icon_file,
        localVersion: local ? local.version : null,
        localReleased: local ? local.released : null,
      };
    });
    updateGroups();
    
    const installedCount = installedApps.filter(a => !a.system).length;
    const privGroups = (repo.private && repo.private.groups) || [];
    SUB = {n: repoApps.length, m: installedCount, g: privGroups};
    renderSub();
    updateCounts();
    render();
  } catch(e) {
    showError(t('loadFail').replace('{e}', e.message));
  }
}

function compareVer(a, b){
  const pa = (a||'0').split('.').map(n => parseInt(n)||0);
  const pb = (b||'0').split('.').map(n => parseInt(n)||0);
  for(let i=0; i<3; i++){
    if((pa[i]||0) > (pb[i]||0)) return 1;
    if((pa[i]||0) < (pb[i]||0)) return -1;
  }
  return 0;
}

function updateCounts(){
  document.getElementById('cntAll').textContent = repoApps.length;
  document.getElementById('cntInstalled').textContent = repoApps.filter(a => a.installed).length;
  document.getElementById('cntUpdates').textContent = repoApps.filter(a => a.upgradable).length;
}

function switchTab(t){
  currentTab = t;
  document.querySelectorAll('.tab').forEach(el => el.classList.toggle('active', el.dataset.tab === t));
  render();
}

function filterApps(){
  searchQuery = document.getElementById('search').value.toLowerCase();
  render();
}

function filterGroup(){
  groupQuery = document.getElementById('groupFilter').value;
  render();
}

function updateGroups(){
  const select = document.getElementById('groupFilter');
  const current = groupQuery;
  const groups = [...new Set(repoApps.map(a => a.group || t('unclassified')))].sort();
  select.innerHTML = `<option value="all">${t('groupAll')}</option>` +
    groups.map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join('');
  select.value = groups.includes(current) ? current : 'all';
  groupQuery = select.value;
}

function render(){
  let list = repoApps;
  if(currentTab === 'installed') list = list.filter(a => a.installed);
  else if(currentTab === 'updates') list = list.filter(a => a.upgradable);
  if(groupQuery !== 'all') list = list.filter(a => (a.group || t('unclassified')) === groupQuery);
  
  if(searchQuery) {
    list = list.filter(a =>
      a.name.toLowerCase().includes(searchQuery)
      || (a.name_en && a.name_en.toLowerCase().includes(searchQuery))
      || (a.changelog && a.changelog.toLowerCase().includes(searchQuery))
      || (a.author && a.author.toLowerCase().includes(searchQuery))
      || descOf(a).toLowerCase().includes(searchQuery));
  }
  
  const box = document.getElementById('list');
  if(!list.length){
    const messages = {all: t('emptyAll'), installed: t('emptyInstalled'), updates: t('emptyUpdates')};
    box.innerHTML = `<div class="empty"><div class="empty-icon">📦</div><div class="empty-text">${messages[currentTab] || t('emptyFilter')}</div></div>`;
    return;
  }
  
  box.innerHTML = '';
  list.forEach(app => box.appendChild(renderCard(app)));
}

/* ── 应用卡片渲染 ── */
function renderCard(app){
  const d = document.createElement('div'); d.className = 'app-card';
  const tag = app.system ? `<span class="app-tag">${t('sysTag')}</span>` : '';
  
  let verHtml = '';
  if(app.installed) {
    if(app.upgradable) {
      verHtml = `<span class="ver-up">v${app.localVersion||'?'} → v${app.version}</span>`;
    } else {
      verHtml = `<span style="opacity:.6">v${app.version}</span>`;
    }
  } else {
    verHtml = `<span style="opacity:.6">v${app.version}</span>`;
  }
  
  const descText = descOf(app);
  let action = '';
  
  if(app.system && app.installed){
    action = app.upgradable
      ? `<button class="btn btn-upgrade" data-action="upgrade" data-id="${app.id}">${t('upgrade')}</button>`
      : `<button class="btn btn-system" disabled>${t('sysBtn')}</button>`;
  } else if(!app.installed){
    action = `<button class="btn btn-install" data-action="install" data-id="${app.id}">${t('install')}</button>`;
  } else if(app.upgradable){
    action = `
      <button class="btn btn-upgrade" data-action="upgrade" data-id="${app.id}">${t('upgrade')}</button>
      <button class="btn btn-uninstall" data-action="uninstall" data-id="${app.id}">${t('uninstall')}</button>`;
  } else {
    action = `
      <button class="btn btn-disabled" disabled>${t('installedBtn')}</button>
      <button class="btn btn-uninstall" data-action="uninstall" data-id="${app.id}">${t('uninstall')}</button>`;
  }
  
  /* 可更新项：版本差异行顺带展示 changelog（desc 已是 changelog 时不重复） */
  const descIsCl = descText === String(app.changelog || '').trim();
  const clLine = (app.upgradable && app.changelog && !descIsCl)
    ? `<div class="app-cl" title="${esc(app.changelog)}"><span class="cl-lb">${t('newTag')}</span>${esc(app.changelog)}</div>`
    : '';
  
  d.innerHTML = `
    <div class="app-icon" style="background:linear-gradient(135deg, ${app.color}40, ${app.color}15)">${iconHtml(app, 'app-icon-image')}</div>
    <div class="app-info">
      <div class="app-name">${esc(dispName(app))} ${tag}</div>
      <div class="app-desc" title="${esc(descText)}">${esc(descText)}</div>
      <div class="app-meta">${app.author ? `<span title="${t('authorLbl')}：${esc(app.author)}">👤 ${esc(app.author)}</span> · ` : ''}${verHtml} · ${fmtSize(app.size)}</div>
      ${clLine}
    </div>
    <div class="app-actions">
      <button class="btn-info" data-action="detail" data-id="${app.id}" title="${t('detailTip')}">ⓘ</button>
      ${action}
    </div>`;
  return d;
}

/* ── 详情弹窗 ── */
let DETAIL_APP = null;
function openDetail(id){
  const app = repoApps.find(a => a.id === id); if(!app) return;
  DETAIL_APP = app;
  
  document.getElementById('dIcon').innerHTML = iconHtml(app, 'app-icon-image');
  document.getElementById('dIcon').style.background = `linear-gradient(135deg, ${app.color}40, ${app.color}15)`;
  
  const tag = document.getElementById('dTag');
  tag.style.display = app.system ? 'inline-block' : 'none';
  tag.textContent = t('sysTag');
  
  const nameEl = document.getElementById('dName');
  nameEl.innerHTML = esc(dispName(app)) + ' ';
  nameEl.appendChild(tag);
  
  document.getElementById('dMeta').textContent =
    `v${app.version}` + (app.author ? ` · 👤 ${app.author}` : '') + (app.group ? ` · ${app.group}` : '');
  
  const curV = app.localVersion || t('notInstalledV');
  const latestV = app.version;
  
  const cells = [
    {lb: t('curVer'), vl: curV, sub: app.localReleased ? fmtTime(app.localReleased) : (app.installed ? t('onDevice') : '—')},
    {lb: t('latestVer'), vl: 'v' + latestV, sub: app.released ? fmtTime(app.released) : '—'},
    {lb: t('authorCell'), vl: app.author || '—', sub: app.author ? t('devSub') : t('noAuthor')},
    {lb: t('typeCell'), vl: app.system ? t('sysType') : t('userType'), sub: app.installed ? t('onDevice') : t('notInstalled')},
    {lb: t('sizeCell'), vl: fmtSize(app.size), sub: app.id},
  ];
  
  document.getElementById('dVerGrid').innerHTML = cells.map(c => `
    <div class="verCell">
      <div class="lb">${c.lb}</div>
      <div class="vl">${esc(String(c.vl))}</div>
      <div class="sub">${esc(String(c.sub))}</div>
    </div>`).join('');
    
  document.getElementById('dDesc').textContent = descOf(app);
  document.getElementById('dChangelog').innerHTML = clUL(app.changelog);
  document.getElementById('detailMask').classList.add('show');
}

function closeDetail(){
  document.getElementById('detailMask').classList.remove('show');
  DETAIL_APP = null;
}
document.getElementById('detailMask').addEventListener('click', e => { if(e.target.id === 'detailMask') closeDetail(); });
document.getElementById('codeMask').addEventListener('click', e => { if(e.target.id === 'codeMask') closeCodeModal(); });
window.addEventListener('keydown', e => { if(e.key === 'Escape') { closeDetail(); closeCodeModal(); document.getElementById('confirmMask').classList.remove('show'); } });

/* ── 事件委托 ── */
document.addEventListener('click', async (e) => {
  const btn = e.target.closest('button[data-action]');
  if(!btn) return;
  const id = btn.dataset.id, action = btn.dataset.action;

  if(action === 'detail'){ openDetail(id); return; }

  if(action === 'install' || action === 'upgrade'){
    try{
      const r = await installWithProgress(id, action);
      clearBusy();
      if(r.ok){
        if(id === 'store' && action === 'upgrade'){
          alert(t('storeUpgraded'));
          setTimeout(() => location.reload(), 600); return;
        }
        loadData();
      } else {
        alert(t('opFail') + r.msg);
      }
    } catch(ex){
      clearBusy();
      if(action === 'upgrade' && id === 'store'){ setTimeout(() => location.reload(), 600); return; }
      alert(t('reqFail') + ex.message);
    }
    return;
  }

  if(action === 'uninstall'){
    if(!(await showConfirm(t('confirmUninstall'), t('uninstallMsg').replace('{name}', DETAIL_APP ? dispName(DETAIL_APP) : id)))) return;
    
    setBusy(t('uninstalling'));
    try{
      const r = await api('/api/uninstall?id=' + encodeURIComponent(id));
      clearBusy();
      if(r.ok){ loadData(); }
      else { alert(t('uninstallFail') + r.msg); }
    } catch(ex){
      clearBusy(); alert(t('reqFail') + ex.message);
    }
    return;
  }
});

function showError(msg){
  document.getElementById('list').innerHTML = `<div class="error">⚠️ ${msg}</div>`;
}

// 初始化
applyLang();
loadData();
</script>
</body>
</html>"""

def render_page():
    """把 LAUNCHER_URL 注入到前端 JS 全局变量。

    前端优先取 iframe referrer 的 origin（Launcher 页面的真实来源），
    其次用当前页面 hostname + launcher 端口（手机直连应用页场景），
    最后回退配置文件推导值。保证 host=0.0.0.0 时手机端也能请求到 Launcher。
    """
    inject = (
        "<script>window.LAUNCHER_URL=(function(){"
        "try{if(document.referrer){var u=new URL(document.referrer);if(u.origin)return u.origin;}}catch(e){}"
        f"try{{if(location.hostname)return location.protocol+'//'+location.hostname+':{LAUNCHER_PORT}';}}catch(e){{}}"
        f"return '{LAUNCHER_URL}';"
        "})();</script>"
    )
    return HTML.replace("</head>", inject + "</head>", 1)


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html;charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(render_page().encode("utf-8"))

    def log_message(self, *a):
        pass

if __name__ == "__main__":
    print(f"Store → http://127.0.0.1:{PORT}")
    ThreadingHTTPServer((os.environ.get("APP_HOST", "127.0.0.1"), PORT), H).serve_forever()