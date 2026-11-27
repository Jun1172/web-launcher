"""pwcrypto - 分组口令加密（发布端与 Launcher 端共用）

用途：把"私有分组清单"用口令加密成 private/<group>.json.enc 放在静态仓库上。
没口令的人拿到文件也读不出任何应用名/包地址；口令轮换 = 用新口令重加密。

格式（v1，全二进制）：
    magic "WBENC1"(6B) + salt(16B) + iv(16B) + ciphertext + hmac_sha256(32B)

密钥派生：PBKDF2-HMAC-SHA256(口令, salt, 200000 轮, 64B) → AES 密钥 32B + HMAC 密钥 32B。
加密体：AES-256-CTR；完整性：HMAC-SHA256 覆盖 magic|salt|iv|ciphertext（encrypt-then-MAC）。

实现策略：
    优先用 cryptography 库的 AES（快、经过大量实战检验）；
    环境没有它时（OTA zip 自带的内嵌 runtime 只有 pip）自动落到内置纯 Python AES
    ——清单只有几 KB，速度完全够用。两种实现的输出逐字节一致（有对拍测试）。
"""
import hashlib
import hmac as _hmac
import os

MAGIC = b"WBENC1"
_SALT_LEN = 16
_IV_LEN = 16
_TAG_LEN = 32
_ITERATIONS = 200_000


def _derive_keys(password: str, salt: bytes):
    """PBKDF2 派生 (AES 密钥 32B, HMAC 密钥 32B)。"""
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS, dklen=64)
    return dk[:32], dk[32:]


# ──────────────────── 纯 Python AES-256（仅加密方向，供 CTR 使用） ────────────────────
def _gmul(a, b):
    """GF(2^8) 乘法（模 x^8+x^4+x^3+x+1）。"""
    r = 0
    for _ in range(8):
        if b & 1:
            r ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return r


def _build_sbox():
    """由 GF(2^8) 逆元 + 仿射变换程序化生成标准 AES S 盒，避免手抄 256 项出错。"""
    inv = [0] * 256
    for x in range(1, 256):
        for y in range(x, 256):
            if _gmul(x, y) == 1:
                inv[x] = y
                inv[y] = x
                break
    sbox = [0] * 256
    for x in range(256):
        b = inv[x]
        r = b
        for _ in range(4):
            b = ((b << 1) | (b >> 7)) & 0xFF
            r ^= b
        sbox[x] = r ^ 0x63
    return bytes(sbox)


_SBOX = _build_sbox()
# MixColumns 用的 2/3 倍查表（性能优化，结果与 _gmul 一致）
_MUL2 = bytes(_gmul(x, 2) for x in range(256))
_MUL3 = bytes(_gmul(x, 3) for x in range(256))


def _expand_key(key):
    """AES-256 密钥扩展（Nk=8, Nr=14），返回 15 个 16 字节轮密钥。"""
    if len(key) != 32:
        raise ValueError("AES-256 需要 32 字节密钥")
    rcon = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40]
    nk, nr = 8, 14
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]                      # RotWord
            t = [_SBOX[b] for b in t]              # SubWord
            t[0] ^= rcon[i // nk - 1]
        elif i % nk == 4:
            t = [_SBOX[b] for b in t]              # SubWord（AES-256 特有）
        w.append([a ^ b for a, b in zip(w[i - nk], t)])
    return [bytes(w[4 * r]) + bytes(w[4 * r + 1]) + bytes(w[4 * r + 2]) + bytes(w[4 * r + 3])
            for r in range(nr + 1)]


def _shift_rows(s):
    """行循环左移（flat 布局 i = 4*c + r，第 r 行左移 r）。"""
    out = list(s)
    for c in range(4):
        for r in range(4):
            out[4 * c + r] = s[4 * ((c + r) % 4) + r]
    return out


def _mix_columns(s):
    out = []
    for c in range(4):
        a = s[4 * c:4 * c + 4]
        out += [
            _MUL2[a[0]] ^ _MUL3[a[1]] ^ a[2] ^ a[3],
            _MUL2[a[1]] ^ _MUL3[a[2]] ^ a[3] ^ a[0],
            _MUL2[a[2]] ^ _MUL3[a[3]] ^ a[0] ^ a[1],
            _MUL2[a[3]] ^ _MUL3[a[0]] ^ a[1] ^ a[2],
        ]
    return out


def _encrypt_block(rks, block):
    s = list(block)
    rk = rks[0]
    for i in range(16):
        s[i] ^= rk[i]
    for rnd in range(1, 14):
        s = [_SBOX[b] for b in s]
        s = _shift_rows(s)
        s = _mix_columns(s)
        rk = rks[rnd]
        for i in range(16):
            s[i] ^= rk[i]
    s = [_SBOX[b] for b in s]
    s = _shift_rows(s)
    rk = rks[14]
    for i in range(16):
        s[i] ^= rk[i]
    return bytes(s)


def _pure_ctr(key, iv, data):
    """纯 Python AES-256-CTR。iv 作 128 位大端计数器。"""
    rks = _expand_key(key)
    ctr = int.from_bytes(iv, "big")
    out = bytearray()
    for off in range(0, len(data), 16):
        ks = _encrypt_block(rks, ((ctr + off // 16) % (1 << 128)).to_bytes(16, "big"))
        chunk = data[off:off + 16]
        out += bytes(a ^ b for a, b in zip(chunk, ks[:len(chunk)]))
    return bytes(out)


try:  # 优先用 cryptography 的 AES（若环境有）
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms
    from cryptography.hazmat.primitives.ciphers import modes as _modes

    def _aes256_ctr(key, iv, data):
        e = Cipher(algorithms.AES(key), _modes.CTR(iv)).encryptor()
        return e.update(data) + e.finalize()
except ImportError:
    _aes256_ctr = _pure_ctr

CRYPTO_BACKEND = "cryptography" if _aes256_ctr is not _pure_ctr else "pure-python"


# ──────────────────── 对外接口 ────────────────────
def encrypt(password: str, plaintext: bytes) -> bytes:
    """用口令加密。返回 magic|salt|iv|ct|tag 二进制。"""
    salt = os.urandom(_SALT_LEN)
    iv = os.urandom(_IV_LEN)
    enc_key, mac_key = _derive_keys(password, salt)
    ct = _aes256_ctr(enc_key, iv, plaintext)
    tag = _hmac.new(mac_key, MAGIC + salt + iv + ct, hashlib.sha256).digest()
    return MAGIC + salt + iv + ct + tag


def decrypt(password: str, blob: bytes) -> bytes:
    """用口令解密。口令不对/文件损坏抛 ValueError（调用方据此判定口令失效）。"""
    if not isinstance(blob, (bytes, bytearray)) or len(blob) < len(MAGIC) + _SALT_LEN + _IV_LEN + _TAG_LEN:
        raise ValueError("文件不是有效的加密清单")
    blob = bytes(blob)
    if not blob.startswith(MAGIC):
        raise ValueError("文件头不匹配（版本或格式不符）")
    salt = blob[len(MAGIC):len(MAGIC) + _SALT_LEN]
    iv = blob[len(MAGIC) + _SALT_LEN:len(MAGIC) + _SALT_LEN + _IV_LEN]
    ct = blob[len(MAGIC) + _SALT_LEN + _IV_LEN:-_TAG_LEN]
    tag = blob[-_TAG_LEN:]
    enc_key, mac_key = _derive_keys(password, salt)
    good = _hmac.new(mac_key, MAGIC + salt + iv + ct, hashlib.sha256).digest()
    if not _hmac.compare_digest(tag, good):
        raise ValueError("口令不匹配")
    return _aes256_ctr(enc_key, iv, ct)
