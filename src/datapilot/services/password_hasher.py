"""DP-114：口令哈希模块（BR-127 / DEC-20261210-98 / TS-18）。

scrypt（RFC 7914）加盐慢哈希单向存储，自描述串 `scrypt$N$r$p$salt_hex$hash_hex`；
明文口令不进日志/错误信息/异常堆栈；verify 用 hmac.compare_digest 常数时间比较
（防时序侧信道）；损坏/被篡改的串按口令错误处理，不崩溃不泄露内部状态。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

# DEC-20261210-98 / TS-18：N=2^17、r=8、p=1；OpenSSL 默认 maxmem 32 MiB 不够，
# 必须显式提额到 256 MiB（TV-16 真机实证）。
SCRYPT_N = 2**17
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 256 * 1024 * 1024
SALT_BYTES = 16
HASH_BYTES = 32


class PasswordHasher:
    """scrypt 口令哈希；参数可注入（测试用小参数，发布策略默认 N=2^17）。"""

    def __init__(
        self,
        n: int = SCRYPT_N,
        r: int = SCRYPT_R,
        p: int = SCRYPT_P,
        maxmem: int = SCRYPT_MAXMEM,
    ) -> None:
        self._n = n
        self._r = r
        self._p = p
        self._maxmem = maxmem

    def hash(self, password: str) -> str:
        salt = secrets.token_bytes(SALT_BYTES)
        digest = self._derive(password, salt, self._n, self._r, self._p)
        return f"scrypt${self._n}${self._r}${self._p}${salt.hex()}${digest.hex()}"

    def verify(self, password: str, encoded: str) -> bool:
        """口令校验；串损坏/参数异常一律按 False 处理，不崩溃。"""
        parsed = self._parse(encoded)
        if parsed is None:
            return False
        n, r, p, salt, expected = parsed
        try:
            digest = self._derive(password, salt, n, r, p)
        except ValueError:
            return False
        return hmac.compare_digest(digest, expected)

    def needs_rehash(self, encoded: str) -> bool:
        """存储串参数 ≠ 当前策略时 True（登录成功后渐进重哈希）。"""
        parsed = self._parse(encoded)
        if parsed is None:
            return True
        n, r, p, _, _ = parsed
        return (n, r, p) != (self._n, self._r, self._p)

    def _derive(self, password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
        return hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=HASH_BYTES,  # 显式 32 字节（默认 64 与自描述串口径不符）
            maxmem=self._maxmem,
        )

    @staticmethod
    def _parse(encoded: str) -> tuple[int, int, int, bytes, bytes] | None:
        try:
            scheme, n_text, r_text, p_text, salt_hex, hash_hex = encoded.split("$")
            if scheme != "scrypt":
                return None
            n, r, p = int(n_text), int(r_text), int(p_text)
            salt = bytes.fromhex(salt_hex)
            digest = bytes.fromhex(hash_hex)
        except (ValueError, AttributeError):
            return None
        if n < 2 or (n & (n - 1)) != 0 or r < 1 or p < 1:
            return None
        if len(salt) != SALT_BYTES or len(digest) != HASH_BYTES:
            return None
        return n, r, p, salt, digest
