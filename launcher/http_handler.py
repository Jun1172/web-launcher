"""http_handler - Launcher HTTP 路由

路由表:
  GET /                         → 首页 HTML（frontend.render_home_html）
  GET /api/apps                 → 已安装应用 + running 标记
  GET /api/repo                 → 仓库应用 + 本地版本/可升级对比
  GET /api/install?id=xxx       → 安装/升级到最新版本
  GET /api/install/progress?id=xxx → 查询安装进度（商店进度条轮询）
  GET /api/uninstall?id=xxx     → 卸载用户应用
  GET /api/open?id=xxx          → 启动应用进程 + 返回 iframe URL
  GET /api/close?id=xxx         → 关闭应用进程树
  GET /api/launcher/version     → launcher 本地 + 远端版本对比
  GET /api/launcher/update      → 后台启动 launcher 自更新
  GET /api/launcher/update/progress → 查询 launcher 更新进度
  GET /api/repo/config          → 读取仓库地址/认证/SSL 配置
  POST /api/repo/config         → 保存仓库配置（原子写 config.json + reload）
  GET /api/store/codes          → 已保存分组口令 + 各自解锁的分组/失效标记
  POST /api/store/codes         → 添加/删除分组口令（action: add|remove）
  GET /stub?id=xxx              → stub 占位页
  GET /font/emoji.woff2         → 内置 emoji 字体子集（老系统图标豆腐块兜底）
"""
import json
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from . import config
from .config import log_error
from . import app_registry
from .config import vt
from .app_registry import find_app
from .process_manager import open_app as pm_open_app, get_port as pm_get_port, procs
from .app_operations import (
    do_install, do_uninstall, get_progress,
    get_launcher_version_info, start_launcher_update, get_launcher_update_progress,
)
from . import repo as repo_mod
from .frontend import render_home_html, stub_html, TEMPLATES_DIR

# /api/apps 允许暴露的应用字段白名单（避免把 app.json 中 env 等敏感字段发给前端）
APP_FIELDS = ("id", "name", "name_en", "icon", "icon_file", "color", "version", "cmd",
              "port", "dock", "group", "system", "changelog", "author",
              "released", "port_conflict", "description")

# ── 应用→launcher 上行通知队列 ──
# 任意 app 可跨源 POST /api/notify 写入；桌面 shell 每 2s 轮询 /api/notify/pending 弹出。
# 队列在 launcher 进程内，app 退出不影响；即使 app 非当前视图/窗口最小化也可弹出。
_NOTIFY_QUEUE = []
_NOTIFY_LOCK = threading.Lock()
_NOTIFY_SEQ = 0
_NOTIFY_MAX = 50  # 防止 shell 未轮询时无限堆积


class Handler(BaseHTTPRequestHandler):
    """Launcher HTTP 请求处理器。"""

    # ── 公共响应辅助 ──
    def _json(self, o):
        b = json.dumps(o, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json;charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(b)

    def do_OPTIONS(self):  # noqa: N802
        """CORS 预检：app 页面(如商店 8100 端口)跨源 POST JSON 到 launcher(8000)
        时，浏览器会先发 OPTIONS。不响应预检会让 POST 直接 Failed to fetch。"""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _html(self, html_text, status=200):
        b = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html;charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _binary(self, data, ctype, cache="public, max-age=3600"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    # 屏蔽默认 stderr 日志
    def log_message(self, fmt, *args):  # noqa: A002  # BaseHTTP 原签名
        pass

    # ── 路由 ──
    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        path = u.path

        # ── 首页 ──
        if path == "/":
            try:
                self._html(render_home_html(
                    config.LAUNCHER_TITLE, config.LAUNCHER_VERSION,
                ))
            except Exception as e:
                # 渲染失败(如模板文件被杀软拦截/损坏)时给出可见错误页,
                # 而非断开连接导致浏览器/窗口双白屏, 便于现场定位
                log_error(f"首页渲染失败: {e}")
                self._html(
                    f"<!DOCTYPE html><html><meta charset='utf-8'>"
                    f"<body style='font-family:system-ui;padding:40px;color:#b91c1c'>"
                    f"<h2>首页渲染失败</h2><p>{e}</p>"
                    f"<p style='color:#666'>常见原因: 杀毒软件拦截了程序文件。"
                    f"请将本目录加入杀软白名单后重试, 详情见 launcher.log</p>"
                    f"</body></html>", status=500)
            return

        # ── 应用列表（带运行状态 + 实际端口）──
        if path == "/api/apps":
            # ?all=1 → 全量列表(含已隐藏应用): 布局设置弹窗需展示隐藏项以便恢复
            include_hidden = q.get("all", ["0"])[0] in ("1", "true")
            src = app_registry.all_apps if include_hidden else app_registry.REGISTRY
            self._json([
                {k: a[k] for k in APP_FIELDS if k in a} | {
                    "running": (procs.get(a["id"]) is not None
                                and procs[a["id"]].poll() is None),
                    "actual_port": pm_get_port(a["id"]),
                }
                for a in src
            ])
            return

        # ── 应用图标文件 ──
        if path == "/api/app-icon":
            aid = q.get("id", [None])[0]
            app = find_app(aid)
            if not app or not app.get("icon_file"):
                self._html("icon not found", status=404)
                return
            rel = Path(str(app["icon_file"]))
            if rel.is_absolute() or ".." in rel.parts:
                self._html("invalid icon path", status=400)
                return
            icon_path = Path(app["_dir"]) / rel
            if not icon_path.is_file():
                self._html("icon not found", status=404)
                return
            content_types = {
                ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".webp": "image/webp", ".svg": "image/svg+xml",
            }
            ctype = content_types.get(icon_path.suffix.lower())
            if not ctype:
                self._html("unsupported icon type", status=415)
                return
            self._binary(icon_path.read_bytes(), ctype, cache="no-store")
            return

        # ── 仓库应用对比（公开索引 + 已解锁私有分组合并视图）──
        if path == "/api/repo":
            try:
                idx = repo_mod.merged_index()
                un = repo_mod.unlock_private()
            except Exception as ex:
                self._json({"error": str(ex), "apps": []})
                return
            local_map = {a["id"]: a for a in (app_registry.system_apps + app_registry.user_apps)}
            sys_ids = {s["id"] for s in app_registry.system_apps}
            out = []
            for m in idx.get("apps", []):
                aid = m["id"]
                loc = local_map.get(aid)
                # system 只由本地 apps/system 目录决定，不取仓库元数据
                # （否则仓库 index.json 标 system:true 的用户应用会被误判为不可卸载）
                system = aid in sys_ids
                loc_v = loc.get("version") if loc else None
                remote_v = m.get("version", "0")
                out.append({
                    **m,
                    "local": loc_v,
                    "system": system,
                    "installed": loc is not None,
                    "upgradable": bool(loc_v) and vt(remote_v) > vt(loc_v),
                })
            self._json({
                "apps": out,
                "private": {
                    "groups": sorted(un["groups"]),
                    "dead_codes": sorted(un["dead"]),
                },
            })
            return

        # ── 商店分组口令：列表 / 添加 / 删除 ──
        if path == "/api/store/codes":
            codes = config.load_store_codes()
            try:
                un = repo_mod.unlock_private()
            except Exception:
                un = {"groups": {}, "dead": set(codes)}
            by_code = {}
            for g, code in un["groups"].items():
                by_code.setdefault(code, []).append(g)
            self._json({
                "codes": codes,
                "unlocked": {c: sorted(gs) for c, gs in by_code.items()},
                "dead": sorted(set(codes) - set(by_code)),
            })
            return

        # ── 仓库配置（供 settings 应用读写）──
        # 不回传 auth_pass 明文：只告知"是否已设置认证"。
        if path == "/api/repo/config":
            auth = config.REPO_AUTH
            self._json({
                "url": config.REPO_URL,
                "auth_user": auth[0] if auth else "",
                "auth_set": bool(auth),
                "verify_ssl": config.VERIFY_SSL,
            })
            return

        # ── 用户布局配置（dock / hidden / theme / layout 覆盖层）──
        if path == "/api/layout":
            from . import layout
            from .frontend import DEFAULT_THEME, DEFAULT_LAYOUT
            ly = layout.load_layout()
            # dock=None 表示 layout.json 未保存过，前端用 app.json 默认值显示
            self._json({
                "dock": ly.get("dock"),
                "hidden": ly.get("hidden", []),
                "theme": ly.get("theme", DEFAULT_THEME),
                "layout": ly.get("layout", DEFAULT_LAYOUT),
            })
            return

        # ── UI 配置（窗口按钮 / 动效开关，源自 config.json 的 ui 节）──
        if path == "/api/ui/config":
            # 每次从磁盘读取，使 config.json 修改即时生效（无需重启 launcher）
            cfg = config.load_config()
            ui = cfg.get("ui", {})
            self._json({
                "show_window_buttons": ui.get("show_window_buttons", True),
                "fx_enabled": ui.get("fx_enabled", True),
                "fx_particle_count": ui.get("fx_particle_count", 38),
                # 分项开关：可只关掉某一类动效，其余保留
                "fx_pointer_glow": ui.get("fx_pointer_glow", True),
                "fx_meteor": ui.get("fx_meteor", True),
                "fx_ripple": ui.get("fx_ripple", True),
            })
            return

        # ── 应用上行通知：取走并清空待弹队列（桌面 shell 轮询调用）──
        if path == "/api/notify/pending":
            with _NOTIFY_LOCK:
                out = list(_NOTIFY_QUEUE)
                _NOTIFY_QUEUE.clear()
            self._json({"items": out})
            return

        # ── 运行时状态查询 ──
        if path == "/api/runtime/status":
            from . import runtime_bootstrap
            self._json(runtime_bootstrap.get_runtime_status())
            return

        # ── 运行时手动下载触发 ──
        if path == "/api/runtime/download":
            from . import runtime_bootstrap
            runtime_bootstrap.download_runtime_async()
            self._json({"ok": True, "msg": "已启动运行时下载"})
            return

        # ── 安装/升级到最新 ──
        if path == "/api/install":
            aid = q.get("id", [None])[0]
            ok, msg = do_install(aid)
            self._json({"ok": ok, "msg": msg})
            return

        # ── 安装进度查询（商店进度条轮询）──
        if path == "/api/install/progress":
            aid = q.get("id", [None])[0]
            self._json(get_progress(aid) if aid else
                       {"percent": 0, "stage": "缺少 id", "done": True, "ok": False, "msg": "缺少 id"})
            return

        # ── 卸载 ──
        if path == "/api/uninstall":
            aid = q.get("id", [None])[0]
            ok, msg = do_uninstall(aid)
            self._json({"ok": ok, "msg": msg})
            return

        # ── 启动应用 ──
        if path == "/api/open":
            aid = q.get("id", [None])[0]
            app = find_app(aid)
            if not app:
                self._json({"ok": False, "url": None, "reason": "应用不存在"})
                return
            # launcher 分配端口 + 启动 + 等待就绪，返回结构化结果 {"ok","running","port"}
            result = pm_open_app(app)
            if not app.get("cmd"):
                # stub 应用（无进程，纯占位页）
                self._json({"ok": True, "url": f"/stub?id={app['id']}", "reason": None})
            elif result["ok"]:
                port = result.get("port")
                # 有端口则返回 iframe URL，无端口应用返回 url=None。
                # URL 的主机取自浏览器请求头 Host：用 IP 访问就返回 IP，
                # 用 127.0.0.1 访问就返回 127.0.0.1（桌面/嵌入式远程访问都能打开）。
                url = None
                if port:
                    req_host = (self.headers.get("Host") or "127.0.0.1").rsplit(":", 1)[0]
                    url = f"http://{req_host}:{port}"
                self._json({"ok": True, "url": url, "reason": None})
            else:
                # 启动失败（进程崩溃/端口被占/正在启动中）
                self._json({"ok": False, "url": None,
                            "reason": result.get("reason")
                                      or "应用启动失败（进程崩溃或端口被占）"})
            return

        # ── 关闭应用（进程树）──
        if path == "/api/close":
            from .process_manager import close_app
            aid = q.get("id", [None])[0]
            close_app(aid)
            self._json({"ok": True})
            return

        # ── Launcher 版本检查 ──
        if path == "/api/launcher/version":
            self._json(get_launcher_version_info())
            return

        # ── Launcher 自更新 ──
        if path == "/api/launcher/update":
            self._json(start_launcher_update())
            return

        # ── Launcher 更新进度 ──
        if path == "/api/launcher/update/progress":
            self._json(get_launcher_update_progress())
            return

        # ── stub 占位页 ──
        if path == "/stub":
            aid = q.get("id", [None])[0]
            app = find_app(aid)
            if not app:
                self._html("Not Found", status=404)
                return
            self._html(stub_html(app))
            return

        # ── 内置 emoji 字体子集（解决老 Win10/Server 缺 Segoe UI Emoji 字形的豆腐块）──
        if path == "/font/emoji.woff2":
            p = TEMPLATES_DIR / "fonts" / "emoji-subset.woff2"
            if p.is_file():
                self._binary(p.read_bytes(), "font/woff2")
            else:
                self._html("font not found", status=404)
            return

        # ── 404 fallback ──
        self._html(
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<title>404 Not Found</title></head>"
            "<body style='font-family:system-ui;display:flex;align-items:center;"
            "justify-content:center;height:100vh;margin:0;color:#888'>"
            "<div style='text-align:center'><h1 style='margin:0'>404</h1>"
            "<p>页面不存在</p></div></body></html>",
            status=404,
        )

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        path = u.path
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except Exception:
            self._json({"ok": False, "msg": "请求体不是合法 JSON"})
            return

        # ── 保存仓库配置 ──
        if path == "/api/repo/config":
            url = str(data.get("url", "") or "")
            auth_user = str(data.get("auth_user", "") or "")
            auth_pass = str(data.get("auth_pass", "") or "")
            verify_ssl = bool(data.get("verify_ssl", False))
            try:
                config.save_repo_config(url, auth_user, auth_pass, verify_ssl)
                self._json({"ok": True, "msg": "已保存，配置已实时刷新"})
            except Exception as e:
                self._json({"ok": False, "msg": f"保存失败: {e}"})
            return

        # ── 商店分组口令：添加 / 删除（落盘本机 config.json）──
        if path == "/api/store/codes":
            action = str(data.get("action", ""))
            code = str(data.get("code", "")).strip()
            if action not in ("add", "remove"):
                self._json({"ok": False, "msg": "action 必须为 add 或 remove"})
                return
            if not code:
                self._json({"ok": False, "msg": "口令不能为空"})
                return
            codes = config.load_store_codes()
            if action == "add":
                if code in codes:
                    self._json({"ok": True, "msg": "口令已存在", "groups": []})
                    return
                codes.append(code)
                config.save_store_codes(codes)
                try:
                    un = repo_mod.unlock_private(force=True)
                except Exception as e:
                    self._json({"ok": True, "msg": "口令已保存（仓库暂不可达，稍后自动生效）", "groups": []})
                    return
                groups = sorted(g for g, c in un["groups"].items() if c == code)
                if groups:
                    self._json({"ok": True, "msg": "解锁成功", "groups": groups})
                else:
                    self._json({"ok": True, "msg": "口令已保存，但当前没有解不开任何分组（可能已轮换失效）", "groups": []})
            else:
                if code not in codes:
                    self._json({"ok": False, "msg": "口令不存在"})
                    return
                codes.remove(code)
                config.save_store_codes(codes)
                try:
                    repo_mod.unlock_private(force=True)
                except Exception:
                    pass
                self._json({"ok": True, "msg": "口令已删除"})
            return

        # ── 保存用户布局配置（支持部分更新：dock/hidden/theme/layout 任一可选）──
        if path == "/api/layout":
            from . import layout
            from .frontend import THEMES, LAYOUTS
            dock = data.get("dock")
            hidden = data.get("hidden")
            theme = data.get("theme")
            layout_id = data.get("layout")
            # dock/hidden 若提供则必须为数组；theme 必须在 THEMES 中；layout 必须在 LAYOUTS 中
            if dock is not None and not isinstance(dock, list):
                self._json({"ok": False, "msg": "dock 必须为数组"}); return
            if hidden is not None and not isinstance(hidden, list):
                self._json({"ok": False, "msg": "hidden 必须为数组"}); return
            if theme is not None and theme not in THEMES:
                self._json({"ok": False, "msg": f"未知主题: {theme}"}); return
            if layout_id is not None and layout_id not in LAYOUTS:
                self._json({"ok": False, "msg": f"未知布局: {layout_id}"}); return
            try:
                layout.save_layout(dock, hidden, theme, layout_id)
                # dock/hidden 变化才需要刷新注册表；theme/layout 仅影响前端渲染
                if dock is not None or hidden is not None:
                    app_registry.reload_apps()
                self._json({"ok": True, "msg": "已保存"})
            except Exception as e:
                self._json({"ok": False, "msg": f"保存失败: {e}"})
            return

        # ── 应用上行通知：写入队列（任意 app 可跨源 POST）──
        if path == "/api/notify":
            title = str(data.get("title", "") or "").strip()
            body = str(data.get("body", "") or "").strip()
            app = str(data.get("app", "") or "").strip()
            icon = str(data.get("icon", "") or "").strip()
            if not (title or body):
                self._json({"ok": False, "msg": "title/body 不能都为空"})
                return
            global _NOTIFY_SEQ
            with _NOTIFY_LOCK:
                _NOTIFY_SEQ += 1
                item = {"id": _NOTIFY_SEQ, "app": app, "icon": icon,
                        "title": title, "body": body, "ts": time.time()}
                _NOTIFY_QUEUE.append(item)
                if len(_NOTIFY_QUEUE) > _NOTIFY_MAX:
                    _NOTIFY_QUEUE[:] = _NOTIFY_QUEUE[-_NOTIFY_MAX:]
            self._json({"ok": True, "id": _NOTIFY_SEQ})
            return

        self._json({"ok": False, "msg": "未知 POST 路由"})
