/* _shared.js - 跨布局通用逻辑
 * 约定：每个布局 HTML 须实现 buildHome()；可选 updateDots() / onDragH(dx) / onDragHReset() / onSwipeH(dx)
 *   buildHome()    - 根据 APPS 渲染桌面图标（必须）
 *   updateDots()   - 更新运行状态指示器（可选）
 *   onDragH(dx)    - 横向拖动跟手（可选，分页布局用）
 *   onDragHReset() - 拖动结束重置过渡（可选）
 *   onSwipeH(dx)   - 横向滑动结束（可选，dx>0 右滑翻上页，dx<0 左滑翻下页）
 */
const THEMES = __THEMES__;
const LAYOUTS = __LAYOUTS__;
let currentTheme='tech-dark';
let currentLayout='grid';
let APPS=[], current=null, recentsOpen=false, suppress=false;
const pages={}, openedOrder=[];
const $=id=>document.getElementById(id);

/* ── 中英文切换（launcher 自身 UI）──
 * 静态文案：<span data-i18n="key">中文默认</span>；含 HTML 的用 data-i18n-html。
 * 动态文案：t('key')。语言存 localStorage('ps_lang')，默认 zh。
 * THEMES/LAYOUTS 名称由后端注入（中文），前端 THEME_I18N/LAYOUT_I18N 提供英文映射。 */
const I18N = {
  greeting_morning: {zh:'早上好', en:'Good morning'},
  greeting_afternoon: {zh:'下午好', en:'Good afternoon'},
  greeting_evening: {zh:'晚上好', en:'Good evening'},
  greeting_welcome: {zh:'欢迎使用', en:'Welcome to'},
  recents_title: {zh:'最近任务', en:'Recent apps'},
  recents_clear: {zh:'全部清除', en:'Clear all'},
  recents_collapse: {zh:'▼ 收起', en:'▼ Collapse'},
  recents_collapse_short: {zh:'收起', en:'Collapse'},
  recents_tip: {zh:'上滑卡片清除单个 · 空白处下滑关闭 · 点击卡片回到应用',
                en:'Swipe card up to close · Swipe down on blank area to dismiss · Tap card to resume'},
  recents_empty: {zh:'没有运行中的应用', en:'No running apps'},
  proc_running: {zh:'进程运行中', en:'Process running'},
  proc_running_bg: {zh:'进程运行中（后台）', en:'Process running (background)'},
  proc_keepalive: {zh:'页面保活中', en:'Page kept alive'},
  layout_title: {zh:'布局编辑', en:'Layout settings'},
  layout_desc_grid: {zh:'切换桌面布局风格与配色；勾选 <b style="color:var(--text-primary)">Dock</b> 常驻底部，勾选 <b style="color:var(--text-primary)">自启</b> 随 launcher 启动在后台运行（不开页面），勾选 <b style="color:var(--danger)">隐藏</b> 从桌面移除；「启动自动进入」选择 launcher 打开后自动展示的应用。所有修改即时生效。',
                     en:'Switch desktop layout & theme; tick <b style="color:var(--text-primary)">Dock</b> to pin at bottom, tick <b style="color:var(--text-primary)">Autostart</b> to run at launcher startup in background (no page), tick <b style="color:var(--danger)">Hidden</b> to remove from desktop; "Auto-enter" picks the app shown when launcher opens. All changes apply instantly.'},
  layout_desc_metro: {zh:'切换桌面布局风格与配色；勾选 <b style="color:var(--text-primary)">Dock</b> 常驻顶部为大磁贴，勾选 <b style="color:var(--text-primary)">自启</b> 随 launcher 启动在后台运行（不开页面），勾选 <b style="color:var(--danger)">隐藏</b> 从桌面移除；「启动自动进入」选择 launcher 打开后自动展示的应用。所有修改即时生效。',
                      en:'Switch desktop layout & theme; tick <b style="color:var(--text-primary)">Dock</b> to pin on top as large tiles, tick <b style="color:var(--text-primary)">Autostart</b> to run at launcher startup in background (no page), tick <b style="color:var(--danger)">Hidden</b> to remove from desktop; "Auto-enter" picks the app shown when launcher opens. All changes apply instantly.'},
  layout_desc_sidebar: {zh:'切换桌面布局风格与配色；勾选 <b style="color:var(--text-primary)">Dock</b> 常驻侧栏置顶，勾选 <b style="color:var(--text-primary)">自启</b> 随 launcher 启动在后台运行（不开页面），勾选 <b style="color:var(--danger)">隐藏</b> 从桌面移除；「启动自动进入」选择 launcher 打开后自动展示的应用。所有修改即时生效。',
                        en:'Switch desktop layout & theme; tick <b style="color:var(--text-primary)">Dock</b> to pin at sidebar top, tick <b style="color:var(--text-primary)">Autostart</b> to run at launcher startup in background (no page), tick <b style="color:var(--danger)">Hidden</b> to remove from desktop; "Auto-enter" picks the app shown when launcher opens. All changes apply instantly.'},
  layout_style: {zh:'布局风格', en:'Layout style'},
  theme_style: {zh:'桌面风格', en:'Theme'},
  hide_all: {zh:'全部隐藏', en:'Hide all'},
  show_all: {zh:'全部显示', en:'Show all'},
  sys_tag: {zh:'系统', en:'SYS'},
  hidden_tag: {zh:'隐藏', en:'Hidden'},
  loading: {zh:'加载中…', en:'Loading…'},
  no_apps: {zh:'暂无应用', en:'No apps yet'},
  load_failed: {zh:'加载失败：', en:'Load failed: '},
  saved: {zh:'已保存', en:'Saved'},
  save_failed: {zh:'保存失败', en:'Save failed'},
  theme_switched: {zh:'风格已切换：', en:'Theme switched: '},
  layout_switching: {zh:'布局切换中…', en:'Switching layout…'},
  back_home: {zh:'回桌面', en:'Home'},
  back_home_home: {zh:'🏠 回桌面', en:'🏠 Home'},
  exit_app: {zh:'✕ 退出', en:'✕ Exit'},
  starting: {zh:'正在启动', en:'Starting'},
  starting2: {zh:'正在拉起进程，等待端口就绪…', en:'Launching process, waiting for port ready…'},
  bg_running: {zh:'后台运行中', en:'running in background'},
  start_failed: {zh:'启动失败', en:'failed to start'},
  see_log: {zh:'完整日志见应用目录 data/app-output.log', en:'Full log in app dir data/app-output.log'},
  unknown_reason: {zh:'未知原因', en:'Unknown reason'},
  close_confirm: {zh:'确定关闭所有 {n} 个运行中的应用？（进程将被回收）',
                  en:'Close all {n} running apps? (processes will be terminated)'},
  closed_n: {zh:'已关闭 {n} 个后台进程', en:'Terminated {n} background processes'},
  rt_wheels: {zh:'依赖包下载中', en:'Downloading packages'},
  rt_runtime: {zh:'运行时下载中', en:'Downloading runtime'},
  rt_deploying: {zh:'正在部署运行时…', en:'Deploying runtime…'},
  rt_missing: {zh:'⚠ 运行时缺失', en:'⚠ Runtime missing'},
  rt_retry: {zh:'点击重试', en:'Tap to retry'},
  rt_checking: {zh:'正在检查运行环境…', en:'Checking runtime…'},
  rt_confirm_dl: {zh:'Python 运行时缺失，是否立即下载？\n\n下载完成后会自动部署运行时和依赖包。',
                  en:'Python runtime is missing. Download now?\n\nRuntime and packages will be deployed automatically after download.'},
  rt_dl_start: {zh:'正在启动运行时和依赖包下载…', en:'Starting runtime & package download…'},
  rt_dl_ok: {zh:'下载已开始，请稍候…', en:'Download started, please wait…'},
  rt_dl_fail: {zh:'启动下载失败：', en:'Failed to start download: '},
  rt_req_fail: {zh:'请求失败：', en:'Request failed: '},
  rt_size_unknown: {zh:'大小未知', en:'size unknown'},
  notify_default: {zh:'提醒', en:'Notice'},
  lang_switched: {zh:'已切换为中文', en:'Switched to English'},
  side_pinned: {zh:'置顶', en:'Pinned'},
  side_all_apps: {zh:'全部应用', en:'All apps'},
  app_launcher: {zh:'应用启动器', en:'App Launcher'},
  pick_from_side: {zh:'从左侧选择应用', en:'Pick an app from the left'},
};
const THEME_I18N = {
  'tech-dark': {zh:'深空靛蓝', en:'Deep Indigo'},
  'aurora-pro': {zh:'深空青', en:'Aurora Teal'},
  'light-simple': {zh:'晨雾浅灰', en:'Morning Mist'},
  'light-warm': {zh:'冰川浅蓝', en:'Glacier Blue'},
  'light-mint': {zh:'云雾薰衣草', en:'Lavender Mist'},
  'macos-dock': {zh:'暗夜紫', en:'Midnight Violet'},
};
const LAYOUT_I18N = {
  'grid': {zh:'九宫格', en:'Grid'},
  'list': {zh:'列表式', en:'List'},
  'sidebar': {zh:'侧边栏', en:'Sidebar'},
  'metro': {zh:'磁贴', en:'Metro'},
};
let currentLang='zh';
function t(key, vars){
  const item=I18N[key];
  let s=item?(item[currentLang]!==undefined?item[currentLang]:item.zh):(key);
  if(vars) for(const k in vars) s=s.replace('{'+k+'}', vars[k]);
  return s;
}
function applyI18n(){
  document.querySelectorAll('[data-i18n]').forEach(el=>{
    el.textContent=t(el.dataset.i18n);
  });
  document.querySelectorAll('[data-i18n-html]').forEach(el=>{
    el.innerHTML=t(el.dataset.i18nHtml);
  });
  document.querySelectorAll('[data-i18n-title]').forEach(el=>{
    el.title=t(el.dataset.i18nTitle);
  });
  document.documentElement.lang=currentLang==='zh'?'zh-CN':'en';
}
function setLang(lang){
  currentLang=(lang==='en')?'en':'zh';
  try{localStorage.setItem('ps_lang', currentLang);}catch(e){}
  applyI18n();
  /* 广播语言到所有已打开的应用 iframe（跨源 postMessage；无 i18n 的应用自动忽略） */
  document.querySelectorAll('iframe').forEach(f=>{
    try{f.contentWindow.postMessage({type:'ps-lang', lang:currentLang},'*');}catch(e){}
  });
  const g=$('cwGreeting'); if(g) updateGreeting();
  if(typeof renderThemeList==='function')renderThemeList();
  if(typeof renderLayoutPicker==='function')renderLayoutPicker();
  if($('layoutMask').classList.contains('show'))renderLayoutList();
  if(recentsOpen)renderRecents();
  if(typeof buildHome==='function')buildHome();
  showToast(t('lang_switched'));
}
try{ currentLang=(localStorage.getItem('ps_lang')==='en')?'en':'zh'; }catch(e){}

/* ── 工具 ─ */
function showToast(msg,dur){const d=document.createElement('div');d.className='__toast';
  d.textContent=msg;document.body.appendChild(d);
  setTimeout(()=>{d.style.transition='opacity 0.2s';d.style.opacity='0';
    setTimeout(()=>d.remove(),220);},(dur||1600));}

/* 应用上行通知卡片（系统推送，即使来源 app 非当前视图也弹） */
function showNotify(n){
  const d=document.createElement('div');d.className='__notify';
  d.innerHTML='<div class="n-head"><span class="n-icon">'+esc(n.icon||'🔔')+'</span>'
    +'<span class="n-app">'+esc(n.app||t('notify_default'))+'</span></div>'
    +'<div class="n-title">'+esc(n.title||'')+'</div>'
    +'<div class="n-body">'+esc(n.body||'')+'</div>';
  document.body.appendChild(d);
  requestAnimationFrame(()=>d.classList.add('show'));
  setTimeout(()=>{d.classList.remove('show');
    setTimeout(()=>d.remove(),320);}, 6000);
}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
/* 展示名：英文环境下优先 name_en（app.json 已内置），中文回退 name */
function dispName(a){ return (currentLang==='en'&&a.name_en)?a.name_en:a.name; }
function iconHtml(a, cls){
  const fallback=esc(a.icon||'📦');
  if(!a.icon_file) return fallback;
  const c=cls||'app-icon-image';
  const src='/api/app-icon?id='+encodeURIComponent(a.id);
  return `<img class="${c}" src="${src}" alt="" draggable="false" onerror="this.style.display='none';this.nextElementSibling.style.display='inline'"><span class="${c}-fallback" style="display:none">${fallback}</span>`;
}
/* ── 时钟 / 网络 / 电量 / 问候语 ── */
function updateGreeting() {
  const h = new Date().getHours();
  let key = 'greeting_evening';
  if (h >= 5 && h < 12) key = 'greeting_morning';
  else if (h >= 12 && h < 18) key = 'greeting_afternoon';
  const g=$('cwGreeting'); if(g) g.textContent = t(key) + '，' + t('greeting_welcome');
}

function tick(){
  const d=new Date(), p=n=>String(n).padStart(2,'0');
  const tstr=p(d.getHours())+':'+p(d.getMinutes());
  $('sbTime').textContent=tstr;
  const cwT=$('cwTime'); if(cwT) cwT.textContent=tstr;
  const cwD=$('cwDate');
  if(cwD) cwD.textContent = currentLang==='en'
    ? ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'][d.getDay()]+', '+
      (d.getMonth()+1)+'/'+d.getDate()+'/'+d.getFullYear()
    : `${d.getFullYear()}年${d.getMonth()+1}月${d.getDate()}日 周${'日一二三四五六'[d.getDay()]}`;
  updateGreeting();
}
tick(); setInterval(tick, 1000);

const setNet=()=>$('netIcon').classList.toggle('off',!navigator.onLine);
addEventListener('online',setNet);addEventListener('offline',setNet);setNet();
if(navigator.getBattery)navigator.getBattery().then(b=>{
  const up=()=>{$('battFill').style.width=(b.level*100)+'%';
    $('battFill').style.background=b.charging?'#fbbf24':'var(--success)';
    $('battPct').textContent=Math.round(b.level*100)+'%'+(b.charging?' ⚡':'');};
  up();b.addEventListener('levelchange',up);b.addEventListener('chargingchange',up);});

/* ── 应用打开/关闭 ── */
async function openApp(a){
  let pg=pages[a.id];if(!pg){
    pg=document.createElement('div');pg.className='page';
    const isBg=!a.cmd||(a.cmd&&a.port==null);
    if(isBg){
      pg.innerHTML=`<div class="bar"><span>${iconHtml(a,'app-icon-image')} ${esc(dispName(a))}</span>
        <span><button onclick="goHome()"> ${t('back_home')}</button>
        <button onclick="killApp('${a.id}')">${t('exit_app')}</button></span></div>
        <div class="loading">${t('starting')} ${esc(dispName(a))}…</div>
        <div style="text-align:center;margin-top:40px;color:var(--text-secondary)">${esc(dispName(a))} ${t('bg_running')}</div>`;
    }else{
      pg.innerHTML=`<div class="bar"><span>${iconHtml(a,'app-icon-image')} ${esc(dispName(a))}</span>
        <span><button onclick="goHome()">${t('back_home_home')}</button>
        <button onclick="killApp('${a.id}')">${t('exit_app')}</button></span></div>
        <div class="loading">${t('starting2')}</div>
        <iframe allow="modals" style="display:none"></iframe><div class="gz"></div>`;
    }
    document.body.appendChild(pg);pages[a.id]=pg;openedOrder.push(a.id);}
  pg.classList.add('show');$('home').classList.add('dim');current=a.id;
  const wasRunning=a.running;
  const j=await (await fetch('/api/open?id='+a.id)).json();
  const iframe=pg.querySelector('iframe'),ld=pg.querySelector('.loading');
  if(j.url){
    if(j.ok&&(!wasRunning||!iframe.src)){
      iframe.src=j.url+(j.url.includes('?')?'&':'?')+'lang='+currentLang+'&t='+Date.now();
      iframe.onload=()=>{ld.style.display='none';iframe.style.display='block';};
    }else{ld.style.display='none';iframe.style.display='block';}
  }else if(!j.ok){
    // 启动失败必须可见：否则窗口只剩空白，用户无从下手
    ld.style.display='block';
    ld.innerHTML='❌ '+esc(dispName(a))+' '+t('start_failed')+'<div style="font-size:12px;opacity:.65;margin-top:8px;white-space:pre-line;line-height:1.6">'
      +esc(j.reason||t('unknown_reason'))+'</div>'
      +'<div style="font-size:11px;opacity:.45;margin-top:10px">'+t('see_log')+'</div>';
  }else{ ld.style.display='none'; }
  poll();}

function goHome(){if(recentsOpen)return closeRecents();
  if(!current)return;pages[current].classList.remove('show');
  $('home').classList.remove('dim');current=null;}

async function killApp(id){
  const card=document.querySelector(`#rCards .card[data-id="${id}"]`);
  if(card){card.classList.add('fadeOut');}
  try{await fetch('/api/close?id='+id);}catch(e){}
  if(pages[id]){
    const iframe=pages[id].querySelector('iframe');
    if(iframe){
      const done=new Promise(res=>{
        iframe.onload=()=>{iframe.remove();res();};
        iframe.src='about:blank';
        setTimeout(res,300);
      });
      await done;
    }
    pages[id].style.display='none';
    setTimeout(()=>{
      if(pages[id]&&!pages[id].parentElement)return;
      if(pages[id]){pages[id].remove();delete pages[id];}
      const idx=openedOrder.indexOf(id);if(idx>=0)openedOrder.splice(idx,1);
      if(current===id){current=null;$('home').classList.remove('dim');}
      if(recentsOpen)renderRecents();poll();},50);
  }else{
    const idx=openedOrder.indexOf(id);if(idx>=0)openedOrder.splice(idx,1);
    if(current===id){current=null;$('home').classList.remove('dim');}
    if(recentsOpen)renderRecents();poll();}}

/* ── 最近任务 ── */
/* 全量运行快照(含隐藏应用): id → app 对象, poll() 每 2s 刷新。
 * 自启后台/隐藏应用没有桌面卡片, 靠这份快照进最近任务, 用户才能看到并终止 */
let RUNNING_FULL={};
function openRecents(){recentsOpen=true;renderRecents();$('recents').classList.add('show');}
function closeRecents(){recentsOpen=false;$('recents').classList.remove('show');}
/* 最近任务列表 = 打开过的页面(含页面保活) ∪ 进程在跑但没开页面的应用(自启/隐藏后台) */
function recentsIds(){
  const ids=[...openedOrder];
  Object.keys(RUNNING_FULL).forEach(id=>{if(!ids.includes(id))ids.push(id);});
  return ids;
}
function rCard(id){
  const a=APPS.find(x=>x.id===id)||RUNNING_FULL[id];if(!a)return null;
  const bg=!APPS.find(x=>x.id===id);   // 不在桌面列表 → 隐藏应用, 标注"后台"
  const c=document.createElement('div');c.className='card';c.dataset.id=id;
  c.innerHTML=`<button class="x">✕</button>
    <div class="tile" style="--c:${a.color}">${iconHtml(a,'app-icon-image')}</div>
    <div class="name">${esc(dispName(a))}</div><div class="st">${a.running?(bg?t('proc_running_bg'):t('proc_running')):t('proc_keepalive')}</div>`;
  let sy=null,mvY=0;
  c.addEventListener('pointerdown',e=>{sy=e.clientY;c.setPointerCapture(e.pointerId);c.style.transition='none';});
  c.addEventListener('pointermove',e=>{if(sy==null)return;mvY=e.clientY-sy;if(mvY<0)c.style.transform=`translateY(${mvY}px)`;});
  c.addEventListener('pointerup',e=>{
    if(sy==null)return;const dy=mvY;mvY=0;sy=null;c.style.transition='';c.style.transform='';
    if(dy<-60){killApp(id);return;}
    if(Math.abs(dy)<6)c.click();});
  c.onclick=()=>{if(suppress)return;closeRecents();openApp(a);};
  c.querySelector('.x').onclick=e=>{e.stopPropagation();killApp(id);};
  return c;
}
function renderRecents(){
  const box=$('rCards');box.innerHTML='';
  const ids=recentsIds().slice().reverse();
  if(!ids.length){box.innerHTML='<div class="rEmpty">'+t('recents_empty')+'</div>';return;}
  ids.forEach(id=>{const c=rCard(id);if(c)box.appendChild(c);});
}

$('clearAll').onclick=async ()=>{
  const ids=recentsIds();const n=ids.length;if(!n)return;
  if(!confirm(t('close_confirm',{n:n})))return;
  const all=ids;
  for(const id of all){
    if(pages[id]){
      const iframe=pages[id].querySelector('iframe');
      if(iframe){iframe.src='about:blank';}
      pages[id].style.display='none';
    }
  }
  await new Promise(r=>setTimeout(r,250));
  for(const id of all){ try{await fetch('/api/close?id='+id);}catch(e){} }
  setTimeout(()=>{
    for(const id of all){ if(pages[id]){pages[id].remove();delete pages[id];} }
    openedOrder.length=0;
    RUNNING_FULL={};
    if(current){current=null;$('home').classList.remove('dim');}
    if(recentsOpen)renderRecents();
    poll();
    showToast(t('closed_n',{n:all.length}));},100);};
$('closeR').onclick=closeRecents;

/* ── 主题切换 ── */
function applyTheme(theme){
  if(!THEMES.some(t=>t.id===theme)) theme='tech-dark';
  currentTheme=theme;
  document.documentElement.dataset.theme=theme;
  document.querySelectorAll('.themeBtn').forEach(b=>b.classList.toggle('active',b.dataset.tid===theme));
}
async function initTheme(){
  try{
    const ly=await fetch('/api/layout').then(r=>r.json());
    currentLayout=ly.layout||'grid';
    applyTheme(ly.theme||'tech-dark');
  }catch(e){applyTheme('tech-dark');}
}
async function setTheme(theme){
  applyTheme(theme);
  try{
    await fetch('/api/layout',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({theme})});
    const t=THEMES.find(x=>x.id===theme);
    showToast(t('theme_switched')+(t?t.id:''));
  }catch(e){showToast(t('save_failed'));}
}
function themeName(tid){
  const m=THEME_I18N[tid];
  return m?(m[currentLang]||m.zh):tid;
}
function renderThemeList(){
  const box=$('themeList');if(!box)return;
  box.innerHTML='';
  THEMES.forEach(t=>{
    const b=document.createElement('button');
    b.className='themeBtn'+(t.id===currentTheme?' active':'');
    b.dataset.tid=t.id;
    b.innerHTML=`<span class="sw" style="background:${t.swatch}"></span>${esc(themeName(t.id))}`;
    b.onclick=()=>setTheme(t.id);
    box.appendChild(b);
  });
}

/* ── 布局风格切换 ── */
function layoutName(lid){
  const m=LAYOUT_I18N[lid];
  return m?(m[currentLang]||m.zh):lid;
}
async function setLayout(layout){
  if(!LAYOUTS.some(l=>l.id===layout))return;
  try{
    await fetch('/api/layout',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({layout})});
    showToast(t('layout_switching'));
    setTimeout(()=>location.reload(),300);
  }catch(e){showToast(t('save_failed'));}
}
function renderLayoutPicker(){
  const box=$('layoutPicker');if(!box)return;
  box.innerHTML='';
  LAYOUTS.forEach(l=>{
    const b=document.createElement('button');
    b.className='layoutBtn'+(l.id===currentLayout?' active':'');
    b.dataset.lid=l.id;
    b.innerHTML=`<span>${l.icon||''}</span>${esc(layoutName(l.id))}`;
    b.onclick=()=>setLayout(l.id);
    box.appendChild(b);
  });
}

/* ── 布局编辑模态 ── */
function openLayout(){
  $('layoutMask').classList.add('show');
  renderThemeList();
  renderLayoutPicker();
  renderLayoutList();
}
function closeLayout(){$('layoutMask').classList.remove('show');}
$('layoutBtn').onclick=openLayout;
$('layoutMask').addEventListener('click',e=>{if(e.target.id==='layoutMask')closeLayout();});

async function renderLayoutList(){
  const box=$('layList');
  box.innerHTML='<div style="padding:14px;color:var(--text-secondary)">'+t('loading')+'</div>';
  let apps, ly;
  try{
    [apps, ly] = await Promise.all([
      fetch('/api/apps?all=1').then(r=>r.json()),   // 全量(含已隐藏): 否则隐藏项消失、再保存会被洗掉复活
      fetch('/api/layout').then(r=>r.json())
    ]);
  }catch(e){ box.innerHTML='<div style="padding:14px;color:var(--danger)">'+t('load_failed')+esc(e.message)+'</div>'; return; }

  if(!apps.length){ box.innerHTML='<div style="padding:14px;color:var(--text-secondary)">'+t('no_apps')+'</div>'; return; }

  // 用户未保存过布局时 ly.dock 为 null → 用 app.json 的 dock 默认值显示
  // 一旦用户保存过（哪怕清空），ly.dock 是数组 → 按用户选择判定
  const useLayoutDock = Array.isArray(ly.dock);
  const dockSet = new Set(ly.dock || []);
  const hiddenSet = new Set(ly.hidden || []);

  box.innerHTML='';
  apps.forEach(a=>{
    const inDock = useLayoutDock ? dockSet.has(a.id) : !!a.dock;
    const isHidden = hiddenSet.has(a.id);
    const row=document.createElement('div'); row.className='layRow';
    row.innerHTML=
      '<span class="ic" style="color:'+(a.color||'#888')+'">'+iconHtml(a,'app-icon-image')+'</span>'+
      '<span class="nm">'+esc(dispName(a))+(a.system?'<small>'+t('sys_tag')+'</small>':'')+'</span>'+
      '<label class="cb"><input type="checkbox" data-id="'+a.id+'" data-field="dock" '+(inDock?'checked':'')+'> Dock</label>'+
      '<label class="cb hideLbl"><input type="checkbox" data-id="'+a.id+'" data-field="hidden" '+(isHidden?'checked':'')+'> <span>'+t('hidden_tag')+'</span></label>';
    box.appendChild(row);
  });
}

/* 勾选即保存: 任何 Dock/隐藏 勾选变化都即时生效, 无需保存按钮 */
$('layList').addEventListener('change',e=>{
  if(e.target.matches('input[type=checkbox][data-field]'))saveLayout();
});

/* 全部隐藏/全部显示: 只批量切换「隐藏」勾选并立即保存;
 * Dock 不受此按钮管理, 仍由列表里的 Dock 勾选单独控制 */
async function toggleAllHidden(hide){
  document.querySelectorAll('#layList input[type=checkbox][data-field="hidden"]')
    .forEach(cb=>{ cb.checked=hide; });
  await saveLayout();
}

async function saveLayout(){
  const dock=[], hidden=[];
  document.querySelectorAll('#layList input[type=checkbox]').forEach(cb=>{
    const id=cb.dataset.id, f=cb.dataset.field;
    if(cb.checked){
      if(f==='dock') dock.push(id);
      if(f==='hidden') hidden.push(id);
    }
  });
  try{
    const r=await fetch('/api/layout',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({dock, hidden})
    });
    const j=await r.json();
    if(j.ok){
      showToast(t('saved'));
      await poll();
      if(typeof buildHome==='function')buildHome();
    } else { alert(t('save_failed')+': '+j.msg); }
  }catch(e){ alert(t('rt_req_fail')+e.message); }
}

/* ── 轮询 ── */
async function poll(){
  const prev=APPS.map(a=>a.id).join(',');
  APPS=await (await fetch('/api/apps')).json();
  const cur=APPS.map(a=>a.id).join(',');
  if(prev!==cur&&prev.length&&typeof buildHome==='function')buildHome();
  /* 全量运行快照(含隐藏应用): 供最近任务展示自启/隐藏后台进程 */
  try{
    RUNNING_FULL={};
    (await (await fetch('/api/apps?all=1')).json()).forEach(a=>{
      if(a.running)RUNNING_FULL[a.id]=a;});
  }catch(e){}
  if(typeof updateDots==='function')updateDots();
  if(recentsOpen)renderRecents();
  // 取走应用上行通知并弹出（即使来源 app 非当前视图/窗口最小化）
  try{
    const p=await fetch('/api/notify/pending');const j=await p.json();
    (j.items||[]).forEach(n=>showNotify(n));
  }catch(e){}
}

/* ── 全局手势 ── */
let drag=null;
addEventListener('pointerdown',e=>{
  if(e.target.closest('#homeBar,button,.bar,#statusbar,.card,.modalMask input,.modalMask button'))return;
  drag={x:e.clientX,y:e.clientY,dx:0,dy:0,axis:null};
  if(!recentsOpen&&e.target.setPointerCapture)e.target.setPointerCapture(e.pointerId);});
addEventListener('pointermove',e=>{
  if(!drag)return;drag.dx=e.clientX-drag.x;drag.dy=e.clientY-drag.y;
  if(!drag.axis&&(Math.abs(drag.dx)>8||Math.abs(drag.dy)>8))
    drag.axis=Math.abs(drag.dx)>Math.abs(drag.dy)?'h':'v';
  if(typeof onDragH==='function'&&!recentsOpen&&!current&&drag.axis==='h'){
    onDragH(drag.dx);}});
addEventListener('pointerup',e=>{
  if(!drag)return;const{dx,dy,axis}=drag;drag=null;
  suppress=!!axis&&(Math.abs(dx)>8||Math.abs(dy)>8);
  if(typeof onDragHReset==='function')onDragHReset();
  if(recentsOpen){if(axis==='v'&&dy>70)closeRecents();return;}
  if(!current){
    if(axis==='v'&&dy<-60){openRecents();return;}
    if(axis==='h'&&typeof onSwipeH==='function')onSwipeH(dx);
  } else { if(axis==='v'&&dy<-50)openRecents(); }});
document.addEventListener('click',e=>{
  if(suppress){suppress=false;return;}
  const ic=e.target.closest('.icon');if(!ic)return;
  const a=APPS.find(x=>x.id===ic.dataset.id);if(a)openApp(a);});
$('homeBar').onclick=()=>{if(recentsOpen)closeRecents();else openRecents();};
addEventListener('keydown',e=>{if(e.key==='Escape'){
  if($('layoutMask').classList.contains('show'))closeLayout();
  else goHome();}});

/* ── 初始化 ── */
/* 语言切换按钮（状态栏）：显示目标语言，点击切换并记忆 */
(function initLang(){
  applyI18n();
  const lb=$('langBtn');
  if(!lb)return;
  lb.textContent=currentLang==='zh'?'EN':'中';
  lb.onclick=()=>{
    setLang(currentLang==='zh'?'en':'zh');
    lb.textContent=currentLang==='zh'?'EN':'中';
  };
})();
initTheme();
poll().then(async ()=>{
  if(typeof buildHome==='function')buildHome();
  setInterval(poll,2000);
});

/* ── pywebview 窗口控制（自注入，reload 后不丢） ──
   仅在 pywebview 环境创建：状态栏拖拽 + 8 边缘缩放热区 + 右上角 —▢✕ 按钮。
   非桌面窗口模式（纯 HTTP）下 window.pywebview 不存在 → 静默跳过。
   /api/ui/config 的 show_window_buttons=false 时跳过 —▢✕ 按钮组（嵌入式/kiosk 场景）。 */
var __uiCfg = {show_window_buttons: true, fx_enabled: true, fx_particle_count: 38,
               fx_pointer_glow: true, fx_meteor: true, fx_ripple: true, __loaded: false};
fetch('/api/ui/config').then(r=>r.json()).then(function(c){
  Object.assign(__uiCfg, c);
  __uiCfg.__loaded = true;
  /* 如果窗口壳已经初始化过但当时没拿到配置，这里补一次按钮注入 */
  if(c.show_window_buttons === false){
    document.documentElement.classList.add('no-win-buttons');
  }
}).catch(function(){ __uiCfg.__loaded = true; });

function setupWinChrome(){
  try{
    if(!window.pywebview||!window.pywebview.api)return;
    var api=window.pywebview.api;
    if(typeof api.start_drag!=='function')return;
  }catch(e){return;}
  if(window.__winChromeReady)return;
  window.__winChromeReady=true;

  var sb=document.getElementById('statusbar');
  if(!sb)return;
  var sbR=sb.querySelector('.sbR');
  if(!sbR)return;

  /* 状态栏 = 标题栏：按下拖拽，双击最大化；按钮除外 */
  var lastDown=0;
  sb.addEventListener('pointerdown',function(e){
    if(e.target.closest('button'))return;
    if(e.button!==0)return;
    var now=Date.now();
    if(now-lastDown<350){lastDown=0;api.toggle_maximize();return;}
    lastDown=now;
    api.start_drag();
  });

  /* 边缘缩放热区（页面内不可见 div 触发原生缩放循环） */
  function mkZone(cur,code,css){
    var d=document.createElement('div');
    d.style.cssText='position:fixed;z-index:9998;background:transparent;cursor:'+cur+';'+css;
    d.addEventListener('pointerdown',function(e){
      e.stopPropagation();e.preventDefault();
      try{api.start_resize(code);}catch(_){}
    });
    document.body.appendChild(d);
  }
  mkZone('ew-resize','l','left:0;top:0;width:6px;height:100%;');
  mkZone('ew-resize','r','right:0;top:0;width:6px;height:100%;');
  mkZone('ns-resize','t','left:0;top:0;width:100%;height:6px;');
  mkZone('ns-resize','b','left:0;bottom:0;width:100%;height:6px;');
  mkZone('nwse-resize','tl','left:0;top:0;width:12px;height:12px;');
  mkZone('nesw-resize','tr','right:0;top:0;width:12px;height:12px;');
  mkZone('nesw-resize','bl','left:0;bottom:0;width:12px;height:12px;');
  mkZone('nwse-resize','br','right:0;bottom:0;width:12px;height:12px;');

  /* 右上角窗口控制按钮组 —— 嵌入式/kiosk 场景通过 config.json
     ui.show_window_buttons=false 关闭，前端读 __uiCfg 决定是否注入 */
  if(__uiCfg.show_window_buttons===false)return;

  var grp=document.createElement('span');
  grp.style.cssText='display:flex;align-items:center;gap:2px;margin-left:12px;background:rgba(255,255,255,0.05);border-radius:8px;padding:2px;';
  function mkBtn(svg,title,fn,hoverIn,hoverOut){
    var b=document.createElement('button');
    b.title=title;
    b.style.cssText='background:transparent;border:0;cursor:pointer;padding:6px 8px;border-radius:6px;transition:all 0.15s;display:flex;align-items:center;color:var(--text-secondary);';
    b.innerHTML=svg;
    b.onmouseover=function(){b.style.background='rgba(255,255,255,0.1)';b.style.color='var(--text-primary)';if(hoverIn)hoverIn(b);};
    b.onmouseout=function(){b.style.background='transparent';b.style.color='var(--text-secondary)';if(hoverOut)hoverOut(b);};
    b.onclick=fn;
    return b;
  }
  var minSvg='<svg width="12" height="12" viewBox="0 0 12 12"><rect x="2" y="5.5" width="8" height="1.2" rx="0.6" fill="currentColor"/></svg>';
  var maxSvg='<svg width="12" height="12" viewBox="0 0 12 12"><rect x="2.5" y="2.5" width="7" height="7" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>';
  var closeSvg='<svg width="12" height="12" viewBox="0 0 12 12"><path d="M3.5 3.5L8.5 8.5M8.5 3.5L3.5 8.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>';
  grp.appendChild(mkBtn(minSvg,'最小化',function(){api.minimize_window();}));
  grp.appendChild(mkBtn(maxSvg,'最大化/还原',function(){api.toggle_maximize();}));
  var cb=mkBtn(closeSvg,'关闭',function(){api.close_window();},
    function(b){b.style.background='rgba(248,113,113,0.2)';b.style.color='#f87171';},
    function(b){b.style.background='transparent';b.style.color='var(--text-secondary)';});
  grp.appendChild(cb);
  sbR.appendChild(grp);
}
/* pywebview 注入 window.pywebview 通常在 DOMContentLoaded 之后；
   立即尝试一次，再延时兜底一次（覆盖 reload 时序差异） */
setupWinChrome();
setTimeout(setupWinChrome,300);
setTimeout(setupWinChrome,1500);

/* ══════════════ 运行时状态监控 ══════════════
   检查 Python 运行时是否就绪，缺失时显示下载按钮
   普通用户无需手动操作，首次启动自动下载
*/
var __runtimeStatus = {ready: null, error: null, downloading: false, progress: 0};

function checkRuntimeStatus(){
  fetch('/api/runtime/status')
    .then(function(r){return r.json();})
    .then(function(st){
      __runtimeStatus = st;
      updateRuntimeIndicator();
    })
    .catch(function(e){
      console.error('[runtime] 状态检查失败:', e);
    });
}

function fmtBytes(n){
  n=Number(n)||0;
  if(n<1024) return n.toFixed(0)+' B';
  if(n<1024*1024) return (n/1024).toFixed(1)+' KB';
  if(n<1024*1024*1024) return (n/1024/1024).toFixed(1)+' MB';
  return (n/1024/1024/1024).toFixed(2)+' GB';
}
function fmtRate(n){
  n=Number(n)||0;
  return n<1024 ? n.toFixed(0)+' B/s' : n<1024*1024 ? (n/1024).toFixed(1)+' KB/s' : (n/1024/1024).toFixed(1)+' MB/s';
}
function renderDownloadPanel(title,pct,done,total,speed){
  var ind=document.getElementById('runtimeIndicator');
  var safePct=Math.max(0,Math.min(100,Number(pct)||0));
  ind.innerHTML='<div class="rt-head"><span class="rt-title">⬇ '+esc(title)+'</span><span class="rt-percent">'+safePct+'%</span></div>'
    +'<div class="rt-track"><div class="rt-fill" style="width:'+safePct+'%"></div></div>'
    +'<div class="rt-meta"><span>'+fmtBytes(done)+' / '+(Number(total)>0?fmtBytes(total):t('rt_size_unknown'))+'</span><span>'+fmtRate(speed)+'</span></div>';
  ind.style.display='block';
  ind.style.cursor='default';
  ind.onclick=null;
}

function updateRuntimeIndicator(){
  var ind=document.getElementById('runtimeIndicator');
  if(!ind){console.warn('[runtime] 找不到 runtimeIndicator 元素');return;}
  var st=__runtimeStatus;
  console.log('[runtime] 状态更新:',st);

  if(st.wheels_downloading){
    renderDownloadPanel(t('rt_wheels'),st.wheels_progress,st.wheels_size_downloaded,st.wheels_size_total,st.wheels_speed_bps);
    return;
  }
  if(st.downloading){
    renderDownloadPanel(t('rt_runtime'),st.progress,st.size_downloaded,st.size_total,st.speed_bps);
    return;
  }
  if(st.extracting){
    ind.innerHTML='<div class="rt-head"><span class="rt-title">'+t('rt_deploying')+'</span><span class="rt-percent"></span></div>';
    ind.style.display='block'; ind.style.cursor='default'; ind.onclick=null;
    return;
  }
  if(st.ready===true){
    ind.style.display='none';
    ind.onclick=null;
    return;
  }

  if(st.error || st.ready===false){
    ind.innerHTML='<div class="rt-head"><span class="rt-title">'+t('rt_missing')+'</span><span class="rt-percent">'+t('rt_retry')+'</span></div>';
    ind.style.display='block';
    ind.style.cursor='pointer';
    ind.onclick=function(){
      if(confirm(t('rt_confirm_dl'))) downloadRuntime();
    };
    ind.title=t('rt_retry');
    return;
  }

  ind.innerHTML='<div class="rt-head"><span class="rt-title">'+t('rt_checking')+'</span></div>';
  ind.style.display='block'; ind.style.cursor='default'; ind.onclick=null;
}

function downloadRuntime(){
  console.log('[runtime] 开始下载');
  showToast(t('rt_dl_start'));
  fetch('/api/runtime/download')
    .then(function(r){return r.json();})
    .then(function(j){
      console.log('[runtime] 下载响应:',j);
      if(j.ok){showToast(t('rt_dl_ok'));}
      else showToast(t('rt_dl_fail')+(j.msg||t('unknown_reason')));
    })
    .catch(function(e){console.error('[runtime] 下载失败:',e);showToast(t('rt_req_fail')+e.message);});
}

// 初始化时检查运行时状态，并定时更新
setTimeout(checkRuntimeStatus,800);
setInterval(checkRuntimeStatus,1000);

/* ══════════════ 氛围动态层 ══════════════
   1) 星尘粒子：30 颗小星 + 8 颗大萤火，CSS 动画上浮（GPU 合成）
   2) 鼠标跟随光晕：rAF 平滑插值跟随指针
   3) 时钟呼吸 + 分钟翻转：光晕脉动 + 数字翻入
   4) 流星：7~16s 随机一颗划过
   5) 点击涟漪：磁贴/图标按下扩散光环
   6) 资源守护：窗口最小化/隐藏时 CSS 动画暂停 + rAF 停表
   默认 respect prefers-reduced-motion；ui.fx_enabled=true 时强制开（覆盖 Server 默认关闭系统动画）
   config.json 的 ui.fx_enabled=false 时整体跳过（嵌入式低端设备节能模式） */
function setupAmbientFX(){
  var reduce = false;
  try { reduce = matchMedia('(prefers-reduced-motion: reduce)').matches; } catch(e){}
  if (__uiCfg.fx_enabled === false) return;  /* config.json 显式关闭 → 无条件跳过 */
  if (reduce && __uiCfg.fx_enabled !== true) return;
  /* ↑ 系统"减少动态效果"（老 Win10/Server 默认关闭"显示动画"）：
     默认尊重系统；但 ui.fx_enabled=true 时视为"强制开特效"，无视系统设置。
     Windows Server / RDP 会话的系统动画默认被关，靠这一旁路恢复氛围特效。 */
  if (reduce) document.documentElement.classList.add('fx-force');  /* 解除 CSS 侧 @media reduce 封锁 */

  /* ── 粒子层 ── */
  var layer = document.createElement('div');
  layer.id = 'fx-layer';
  var frag = document.createDocumentFragment();
  /* 注意：不能用 `|| 38` 兜底 —— 0 是合法值（关闭粒子），会被当成 falsy 变回 38 */
  var _pc = __uiCfg.fx_particle_count;
  var count = (typeof _pc === 'number' && isFinite(_pc) && _pc >= 0)
    ? Math.min(Math.floor(_pc), 300)   /* 上限 300，防止手滑写个大值拖垮页面 */
    : 38;
  for (var i = 0; i < count; i++) {
    var s = document.createElement('i');
    var big = i % 5 === 0; /* 每 5 颗出 1 颗大萤火 */
    var size = big ? 3 + Math.random() * 3 : 1.2 + Math.random() * 1.8;
    s.className = 'fx-star' + (big ? ' big' : '');
    s.style.left = (Math.random() * 100).toFixed(2) + '%';
    s.style.width = size.toFixed(1) + 'px';
    s.style.height = size.toFixed(1) + 'px';
    s.style.setProperty('--dur', (big ? 22 + Math.random() * 14 : 13 + Math.random() * 10).toFixed(1) + 's');
    s.style.setProperty('--delay', (-Math.random() * 26).toFixed(1) + 's'); /* 负延迟：一开场就满天星 */
    s.style.setProperty('--peak', (big ? 0.55 + Math.random() * 0.3 : 0.35 + Math.random() * 0.4).toFixed(2));
    s.style.setProperty('--drift', ((Math.random() - 0.5) * 70).toFixed(0) + 'px');
    if (big) s.style.setProperty('--sway-t', (4.5 + Math.random() * 4).toFixed(1) + 's');
    frag.appendChild(s);
  }
  layer.appendChild(frag);
  document.body.appendChild(layer);

  /* ── 资源守护：窗口不可见 → 暂停全部 CSS 动画 + 停 rAF ── */
  function setFrozen(frozen){
    document.documentElement.style.setProperty('--fx-play', frozen ? 'paused' : 'running');
    layer.style.animationPlayState = frozen ? 'paused' : 'running';
  }
  document.addEventListener('visibilitychange', function(){
    setFrozen(document.hidden);
  });

  /* ── 鼠标跟随光晕（窗口隐藏时 rAF 自动降到 ~0 次/秒，无需额外处理） ──
     ui.fx_pointer_glow=false 时整块跳过：不建 DOM、不挂监听、不跑 rAF（省电） */
  if (__uiCfg.fx_pointer_glow !== false) {
  var glow = document.createElement('div');
  glow.id = 'fx-glow';
  document.body.appendChild(glow);
  var tx = innerWidth / 2, ty = innerHeight / 2, gx = tx, gy = ty, seen = false;
  addEventListener('pointermove', function (e) {
    tx = e.clientX; ty = e.clientY;
    if (!seen) { seen = true; document.body.classList.add('fx-ready'); gx = tx; gy = ty; }
  }, { passive: true });
  addEventListener('pointerleave', function () { document.body.classList.remove('fx-ready'); seen = false; });
  (function follow() {
    if (!document.hidden) {
      gx += (tx - gx) * 0.07; /* 慢半拍跟随，产生"拖尾"手感 */
      gy += (ty - gy) * 0.07;
      glow.style.transform = 'translate3d(' + gx.toFixed(1) + 'px,' + gy.toFixed(1) + 'px,0)';
    }
    requestAnimationFrame(follow);
  })();
  }

  /* ── 时钟呼吸 ── */
  var clockEl = document.getElementById('cwTime');
  if (clockEl) clockEl.classList.add('fx-clock-breathe');

  /* ── 分钟翻转：整分时数字翻入（改 tick 之外的独立钩子） ── */
  if (clockEl) {
    var lastMin = new Date().getMinutes();
    var origText = '';
    var flipObs = setInterval(function(){
      if (document.hidden) return;
      var m = new Date().getMinutes();
      if (m !== lastMin) {
        lastMin = m;
        clockEl.classList.remove('fx-flip');
        void clockEl.offsetWidth; /* 强制 reflow 重启动画 */
        clockEl.classList.add('fx-flip');
      }
    }, 1000);
  }

  /* ── 流星：随机间隔生成，划过即自删 ── */
  function spawnMeteor(){
    if (document.hidden) { scheduleMeteor(); return; }
    var m = document.createElement('i');
    m.className = 'fx-meteor';
    m.style.left = (55 + Math.random() * 45) + '%';   /* 右上半区出发 */
    m.style.setProperty('--dur', (0.9 + Math.random() * 0.7).toFixed(2) + 's');
    layer.appendChild(m);
    setTimeout(function(){ m.remove(); }, 2200);
    scheduleMeteor();
  }
  function scheduleMeteor(){
    setTimeout(spawnMeteor, 7000 + Math.random() * 9000);
  }
  /* 注意：ui.fx_meteor=false 时不启动定时器链，也就不再有 setTimeout 唤醒 */
  if (__uiCfg.fx_meteor !== false) scheduleMeteor();

  /* ── 点击涟漪：任何 .icon/.tile 按下时从指针位置扩散 ── */
  if (__uiCfg.fx_ripple !== false) document.addEventListener('pointerdown', function(e){
    var host = e.target.closest ? e.target.closest('.icon, .tile, .card, .themeBtn, .layoutBtn') : null;
    if (!host) return;
    var r = host.getBoundingClientRect();
    if (r.width > 300) return; /* 超大容器不扩散，避免怪异 */
    var rp = document.createElement('i');
    rp.className = 'fx-ripple';
    rp.style.left = (e.clientX - r.left) + 'px';
    rp.style.top = (e.clientY - r.top) + 'px';
    host.appendChild(rp);
    setTimeout(function(){ rp.remove(); }, 600);
  });
}

/* setupAmbientFX 依赖 __uiCfg（/api/ui/config 异步加载），等它就绪后跑一次。
   顶部的 fetch 已设置 __uiCfg，这里轮询等到 __loaded=true 即触发。 */
(function waitUiThenFx(){
  if (__uiCfg.__loaded) { setupAmbientFX(); return; }
  setTimeout(waitUiThenFx, 80);
})();
