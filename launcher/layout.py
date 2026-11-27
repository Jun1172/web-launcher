"""layout - 用户级布局覆盖（存放在 config.json 的 "layout" 节）

职责：
- 读写 config.json 的 "layout" 节（dock / hidden / theme / layout）
- apply_layout(apps)：把布局覆盖到 app.json 扫描结果上

为什么并入 config.json：用户机器上少一个散文件，所有个性化数据
（仓库地址、口令、布局）集中一处。config.json 只属于本机，不随
发布包上传/下发；OTA 更新不会覆盖它。

加载顺序：
  app_registry 扫描 app.json → apply_layout 覆盖 dock / 过滤 hidden
app.json 的 dock 字段降级为"出厂默认值"，仅当布局未覆盖时使用。

兼容：旧版独立的 layout.json 首次读取时自动迁移进 config.json 并删除。
"""
import json

from .config import BASE, CONFIG_JSON, atomic_write_bytes, load_config

_LEGACY_JSON = BASE / "layout.json"


def _read_config():
    # 走 config.load_config()：顺带清理旧版残留的构建产物字段
    try:
        return load_config()
    except (json.JSONDecodeError, OSError, ValueError):
        return {}


def load_layout():
    """读 config.json 的 layout 节；不存在或损坏返回 {}。

    首次调用时若发现旧版独立 layout.json，自动迁移进 config.json 并删除旧文件。
    """
    cfg = _read_config()
    ly = cfg.get("layout")
    if isinstance(ly, dict) and ly:
        return ly
    # 旧文件迁移
    if _LEGACY_JSON.exists():
        try:
            legacy = json.loads(_LEGACY_JSON.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
        if isinstance(legacy, dict) and legacy:
            cfg["layout"] = legacy
            try:
                atomic_write_bytes(
                    CONFIG_JSON,
                    json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8"),
                )
                _LEGACY_JSON.unlink()
            except OSError:
                pass  # 迁移写失败不影响本次读取，下次再试
            return legacy
    return {}


def save_layout(dock=None, hidden=None, theme=None, layout=None):
    """把布局写进 config.json 的 "layout" 节。dock/hidden 为 list[str]，
    theme/layout 为 str；None 表示保留旧值。

    返回写入后的完整布局 dict。
    """
    cur = load_layout()
    if dock is not None:
        cur["dock"] = [str(x) for x in dock if x]
    if hidden is not None:
        cur["hidden"] = [str(x) for x in hidden if x]
    if theme is not None:
        cur["theme"] = str(theme)
    if layout is not None:
        cur["layout"] = str(layout)
    cur.pop("autostart", None)
    cur.pop("autoOpen", None)
    cur["version"] = 1

    cfg = _read_config()
    cfg["layout"] = cur
    atomic_write_bytes(
        CONFIG_JSON, json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
    )
    return cur


def apply_layout(apps):
    """根据布局配置调整 apps 列表：覆盖 dock 字段、过滤 hidden。

    返回新列表（不修改入参）。无布局数据时原样返回。
    """
    layout = load_layout()
    has_dock = "dock" in layout
    has_hidden = "hidden" in layout
    if not has_dock and not has_hidden:
        return list(apps)

    dock_set = set(layout.get("dock") or [])
    hidden_set = set(layout.get("hidden") or [])
    out = []
    for a in apps:
        aid = a.get("id")
        if aid in hidden_set:
            continue
        b = dict(a)
        if has_dock:
            b["dock"] = aid in dock_set
        out.append(b)
    return out
