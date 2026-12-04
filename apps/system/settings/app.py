"""settings —— 系统设置（系统应用）

- 端口从 config.json 读取，默认 8104
- 管理仓库地址 / BASIC 认证 / SSL 证书校验
- 通过 Launcher 的 GET/POST /api/repo/config 读写 config.json 的 repo 节
- 保存后 Launcher 立即 reload_config()，无需重启
"""
import json, os
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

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

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>⚙️ 系统设置</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background-color:#0b1120;
background-image:
  radial-gradient(at 0% 0%, rgba(99,102,241,0.2) 0px, transparent 50%),
  radial-gradient(at 100% 0%, rgba(168,85,247,0.15) 0px, transparent 50%),
  radial-gradient(at 100% 100%, rgba(236,72,153,0.15) 0px, transparent 50%);
background-attachment:fixed;color:#fff;min-height:100vh;padding:16px}
.header{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px;padding:0 4px}
.header h1{font-size:20px;font-weight:600}
.header .sub{font-size:12px;opacity:.6}
.card{background:rgba(255,255,255,.07);border-radius:18px;padding:18px;margin-bottom:14px}
.card h2{font-size:15px;font-weight:600;margin-bottom:14px;display:flex;align-items:center;gap:8px}
.card .desc{font-size:12px;opacity:.5;margin-bottom:14px;line-height:1.6}
.field{margin-bottom:14px}
.field label{display:block;font-size:12px;opacity:.7;margin-bottom:6px;font-weight:500}
.field input[type=text],.field input[type=password]{width:100%;padding:11px 14px;
background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.1);border-radius:12px;
color:#fff;font-size:14px;outline:none;transition:all .15s}
.field input:focus{background:rgba(255,255,255,.12);border-color:rgba(91,140,255,.6)}
.field input::placeholder{color:rgba(255,255,255,.35)}
.switch{display:flex;align-items:center;gap:10px;padding:8px 0}
.switch input{width:18px;height:18px;accent-color:#5b8cff;cursor:pointer}
.switch label{font-size:13px;opacity:.85;cursor:pointer}
.actions{display:flex;gap:10px;margin-top:6px}
.btn{padding:11px 22px;border:none;border-radius:12px;font-size:13px;font-weight:600;
cursor:pointer;transition:all .15s}
.btn:active{transform:scale(.96)}
.btn-primary{background:#5b8cff;color:#fff}
.btn-ghost{background:rgba(255,255,255,.12);color:#fff}
.btn:disabled{opacity:.5;cursor:not-allowed}
.toast{
.toast{
.toast{
.toast{position:fixed;left:50%;top:16px;transform:translateX(-50%);padding:10px 20px;
border-radius:12px;font-size:13px;font-weight:600;z-index:9999;box-shadow:0 6px 24px rgba(0,0,0,.4);
animation:fade .18s}
.toast.ok{background:#27ae60}
.toast.err{background:#e74c3c}
.toast.info{background:#5b8cff}
@keyframes fade{from{opacity:0}}
.hint{font-size:11px;opacity:.45;margin-top:6px;line-height:1.6}
.current{font-size:12px;opacity:.55;margin-top:8px;padding:8px 10px;
background:rgba(255,255,255,.05);border-radius:10px}
.current code{color:#00cec9}
</style>
</head>
<body>
<div class="header">
  <div>
    <h1 data-i18n="title">⚙️ 系统设置</h1>
    <div class="sub" id="sub">正在加载…</div>
  </div>
</div>

<div class="card">
  <h2 data-i18n="repo_title">📦 仓库配置</h2>
  <div class="desc" data-i18n="repo_desc">管理应用商店与 Launcher 自更新所用的仓库地址。保存后立即生效，无需重启 Launcher。切换仓库后请到应用商店刷新验证。</div>

  <div class="field">
    <label data-i18n="label_url">仓库地址 (URL)</label>
    <input type="text" id="url" placeholder="https://example.com" autocomplete="off">
    <div class="hint" data-i18n="hint_url">需含 http(s):// 前缀；末尾的 / 会被自动去掉。该地址下的 index.json 列出所有可安装应用。</div>
  </div>

  <div class="field">
    <label data-i18n="label_user">BASIC 认证用户名（可选）</label>
    <input type="text" id="auth_user" data-i18n-ph="ph_no_auth" placeholder="无需认证则留空" autocomplete="off">
  </div>

  <div class="field">
    <label data-i18n="label_pass">BASIC 认证密码（可选）</label>
    <input type="password" id="auth_pass" data-i18n-ph="ph_pass" placeholder="留空表示不修改已保存的密码" autocomplete="new-password">
    <div class="hint" data-i18n="hint_pass">密码不再回显。留空 + 用户名不变 = 保持原密码；清空用户名 = 删除认证。</div>
  </div>

  <div class="switch">
    <input type="checkbox" id="verify_ssl">
    <label for="verify_ssl" data-i18n="label_ssl">校验 SSL 证书（关闭可连自签证书仓库，但有中间人风险）</label>
  </div>

  <div class="actions">
    <button class="btn btn-primary" id="saveBtn" data-i18n="btn_save">💾 保存配置</button>
    <button class="btn btn-ghost" id="testBtn" data-i18n="btn_test">🔌 测试连接</button>
    <button class="btn btn-ghost" id="reloadBtn" data-i18n="btn_reload">⟳ 重新加载</button>
  </div>

  <div class="current" id="current"></div>
</div>

<script>
const I18N = {
  zh: {
    doc_title:'⚙️ 系统设置', title:'⚙️ 系统设置',
    loading:'正在加载…', loaded:'已加载当前配置', load_fail:'加载失败',
    repo_title:'📦 仓库配置',
    repo_desc:'管理应用商店与 Launcher 自更新所用的仓库地址。保存后立即生效，无需重启 Launcher。切换仓库后请到应用商店刷新验证。',
    label_url:'仓库地址 (URL)',
    hint_url:'需含 http(s):// 前缀；末尾的 / 会被自动去掉。该地址下的 index.json 列出所有可安装应用。',
    label_user:'BASIC 认证用户名（可选）', ph_no_auth:'无需认证则留空',
    label_pass:'BASIC 认证密码（可选）', ph_pass:'留空表示不修改已保存的密码', ph_auth_set:'已设置（留空保持不变）',
    hint_pass:'密码不再回显。留空 + 用户名不变 = 保持原密码；清空用户名 = 删除认证。',
    label_ssl:'校验 SSL 证书（关闭可连自签证书仓库，但有中间人风险）',
    btn_save:'💾 保存配置', btn_test:'🔌 测试连接', btn_reload:'⟳ 重新加载',
    cur_effective:'当前生效：', cur_empty:'(空)', ssl_on:'✓ 校验', ssl_off:'✗ 跳过',
    auth_label:' · 认证: ', pwd_set:'（密码已设置）',
    err_load:'加载失败：', err_save:'保存失败：', err_req:'请求失败：', err_test:'测试失败：', err_conn:'连不上：',
    testing:'正在测试连接…', conn_ok:'✅ 连接成功，仓库共 ', conn_ok_apps:' 个应用'
  },
  en: {
    doc_title:'⚙️ System Settings', title:'⚙️ System Settings',
    loading:'Loading…', loaded:'Configuration loaded', load_fail:'Load failed',
    repo_title:'📦 Repository',
    repo_desc:'Manage the repository URL used by the App Store and Launcher self-update. Changes take effect immediately, no restart needed. After switching, refresh the App Store to verify.',
    label_url:'Repository URL',
    hint_url:'Must start with http(s)://; trailing / is removed automatically. index.json under this URL lists all installable apps.',
    label_user:'BASIC auth username (optional)', ph_no_auth:'Leave empty if no auth',
    label_pass:'BASIC auth password (optional)', ph_pass:'Leave empty to keep saved password', ph_auth_set:'Saved (leave empty to keep)',
    hint_pass:'Password is never echoed back. Empty + same username = keep password; clear username = remove auth.',
    label_ssl:'Verify SSL certificates (disable to allow self-signed repos, at MITM risk)',
    btn_save:'💾 Save', btn_test:'🔌 Test Connection', btn_reload:'⟳ Reload',
    cur_effective:'Current: ', cur_empty:'(empty)', ssl_on:'✓ verified', ssl_off:'✗ skipped',
    auth_label:' · Auth: ', pwd_set:' (password set)',
    err_load:'Load failed: ', err_save:'Save failed: ', err_req:'Request failed: ', err_test:'Test failed: ', err_conn:'Cannot connect: ',
    testing:'Testing connection…', conn_ok:'✅ Connected, ', conn_ok_apps:' apps in repo'
  }
};
let LANG = new URLSearchParams(location.search).get('lang')||localStorage.getItem('ps_lang')||'zh';
function t(k){ return (I18N[LANG]&&I18N[LANG][k])||I18N.zh[k]||k; }
function applyLang(){
  document.querySelectorAll('[data-i18n]').forEach(e=>e.textContent=t(e.dataset.i18n));
  document.querySelectorAll('[data-i18n-ph]').forEach(e=>e.placeholder=t(e.dataset.i18nPh));
  document.title = t('doc_title');
  if(currentCfg) renderCurrent(currentCfg);
}
window.addEventListener('message', e=>{
  const d=e&&e.data;
  if(d&&d.type==='ps-lang'&&(d.lang==='zh'||d.lang==='en')){
    LANG=d.lang; try{localStorage.setItem('ps_lang',LANG);}catch(err){}
    applyLang();
  }
});

function toast(msg,type){
  const el=document.createElement('div');el.className='toast '+(type||'info');el.textContent=msg;
  document.body.appendChild(el);setTimeout(()=>el.remove(),2600);}

async function api(path,opts){
  const r=await fetch(LAUNCHER_URL+path,opts||{});
  return r.json();}

let currentCfg=null;
function renderCurrent(cfg){
  document.getElementById('auth_pass').placeholder =
    cfg.auth_set ? t('ph_auth_set') : t('ph_no_auth');
  document.getElementById('current').innerHTML=t('cur_effective')+'<code>'+String(cfg.url||t('cur_empty')).replace(/<\/?[^>]+>/g,'')+'</code> · SSL '+(cfg.verify_ssl?t('ssl_on'):t('ssl_off'))+(cfg.auth_user?(t('auth_label')+cfg.auth_user+(cfg.auth_set?t('pwd_set'):'')):'');}
async function loadConfig(){
  document.getElementById('sub').textContent=t('loading');
  try{
    const cfg=await api('/api/repo/config');
    currentCfg=cfg;
    document.getElementById('url').value=cfg.url||'';
    document.getElementById('auth_user').value=cfg.auth_user||'';
    document.getElementById('auth_pass').value='';
    document.getElementById('verify_ssl').checked=!!cfg.verify_ssl;
    renderCurrent(cfg);
    document.getElementById('sub').textContent=t('loaded');
  }catch(e){toast(t('err_load')+e.message,'err');document.getElementById('sub').textContent=t('load_fail');}}

async function saveConfig(){
  const body={
    url:document.getElementById('url').value.trim(),
    auth_user:document.getElementById('auth_user').value.trim(),
    auth_pass:document.getElementById('auth_pass').value,
    verify_ssl:document.getElementById('verify_ssl').checked};
  document.getElementById('saveBtn').disabled=true;
  try{
    const r=await api('/api/repo/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    if(r.ok){toast('✅ '+r.msg,'ok');loadConfig();}
    else{toast(t('err_save')+r.msg,'err');}
  }catch(e){toast(t('err_req')+e.message,'err');}
  finally{document.getElementById('saveBtn').disabled=false;}}

async function testConn(){
  document.getElementById('testBtn').disabled=true;
  toast(t('testing'),'info');
  try{
    const r=await api('/api/repo');
    if(r.error){toast('❌ '+t('err_conn')+r.error,'err');return;}
    const n=(r.apps||[]).length;
    toast(t('conn_ok')+n+t('conn_ok_apps'),'ok');
  }catch(e){toast('❌ '+t('err_test')+e.message,'err');}
  finally{document.getElementById('testBtn').disabled=false;}}

document.getElementById('saveBtn').addEventListener('click',saveConfig);
document.getElementById('testBtn').addEventListener('click',testConn);
document.getElementById('reloadBtn').addEventListener('click',loadConfig);

applyLang();
loadConfig();
</script>
</body>
</html>"""


def render_page():
    # 前端优先取 referrer origin，其次 location.hostname + launcher 端口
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
    ThreadingHTTPServer((os.environ.get("APP_HOST", "127.0.0.1"), PORT), H).serve_forever()
