"""repo - 仓库下载通信

职责：
- repo_get(path): 带 BASIC 认证地从远端 REPO_URL 读取原始二进制
- repo_index(): 解析 index.json 为 dict
- unlock_private(): 用本机已存口令解锁私有分组清单（AES 加密的 private/<组>.json.enc）
- merged_index(): 公开索引 + 已解锁私有条目合并（商店列表 / 安装解析共用）
"""
import base64
import json
import time
import urllib.request
from urllib.parse import urlparse

from . import config


def repo_get(path):
    """从 REPO_URL/<path> 拉取二进制内容；返回 urllib response（支持 .read()）。"""
    base_url = (config.REPO_URL or "").strip().rstrip("/")
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("仓库地址未配置或格式无效，请在系统设置中填写 http(s):// 地址")
    url = base_url + "/" + path.lstrip("/")
    req = urllib.request.Request(url)
    if config.REPO_AUTH:
        token = base64.b64encode(f"{config.REPO_AUTH[0]}:{config.REPO_AUTH[1]}".encode()).decode()
        req.add_header("Authorization", "Basic " + token)
    return urllib.request.urlopen(req, timeout=20, context=config.SSL_CTX)


def repo_index():
    """读取远端 index.json，返回 dict。失败抛异常由调用方处理。"""
    return json.loads(repo_get("index.json").read().decode("utf-8"))


# ━━━━━━━━━━━━━━━━━━━━ 私有分组解锁 ━━━━━━━━━━━━━━━━━━━━
# 服务器布局（发布端 publish.py --gen-code 生成）：
#   private/index.json        明文 {"groups": ["etws", ...]}，仅暴露分组名
#   private/<分组>.json.enc   该分组应用条目（与 index.json apps 条目同构），
#                             用分组口令 AES-256-CTR + HMAC 加密（见 pwcrypto）
# 客户端拿本机已存口令逐个尝试解密：解开 = 合并进商店；解不开 = 静默跳过。

_PRIV_TTL = 30.0  # 解锁结果缓存秒数（避免商店每次轮询都拉清单+跑 PBKDF2）
_unlock_cache = {"key": None, "ts": 0.0, "data": None}


def private_group_names():
    """远端私有分组名列表（读明文 private/index.json；不存在/失败 → []）。"""
    try:
        data = json.loads(repo_get("private/index.json").read().decode("utf-8"))
        return [str(g) for g in (data.get("groups") or [])]
    except Exception:
        return []


def unlock_private(force=False):
    """尝试用本机口令解锁所有私有分组。

    返回 dict：
      apps   合并后的应用条目列表（去重保序）
      groups {分组名: 解开它的口令}
      dead   没解开任何分组的口令集合（UI 可标"已失效"）
    结果缓存 _PRIV_TTL 秒；force=True 强制重新拉取。
    """
    codes = config.load_store_codes()
    key = (config.REPO_URL, tuple(codes))
    now = time.monotonic()
    if (not force and _unlock_cache["data"] is not None
            and _unlock_cache["key"] == key and now - _unlock_cache["ts"] < _PRIV_TTL):
        return _unlock_cache["data"]

    from . import pwcrypto
    out = {"apps": [], "groups": {}, "dead": set(codes)}
    if codes:
        for g in private_group_names():
            try:
                blob = repo_get(f"private/{g}.json.enc").read()
            except Exception:
                continue  # 文件拉不到 → 该分组暂不可解锁，不算口令失效
            for code in codes:
                try:
                    apps = json.loads(pwcrypto.decrypt(code, blob).decode("utf-8"))
                except ValueError:
                    continue  # 口令不对 → 试下一个
                except Exception:
                    break      # 解密成功但 JSON 坏 → 文件损坏，换口令无意义
                if isinstance(apps, list):
                    out["apps"].extend(a for a in apps if isinstance(a, dict))
                out["groups"][g] = code
                out["dead"].discard(code)
                break
    out["dead"] = set(out["dead"])
    _unlock_cache.update(key=key, ts=now, data=out)
    return out


def merged_index():
    """公开 index + 已解锁私有条目合并为 {"apps": [...]}。

    商店列表 / 安装解析（_resolve_pkg_meta）统一走这里，
    保证"列表能看到"和"安装下得动"使用同一份视图。
    """
    idx = repo_index()
    un = unlock_private()
    ids = {a.get("id") for a in idx.get("apps", [])}
    extra = [a for a in un["apps"] if a.get("id") not in ids]
    return {"apps": list(idx.get("apps", [])) + extra}
