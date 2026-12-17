"""DP-114 口令哈希模块单元测试（TC-114-01～04 哈希部分，BR-127 / TC-COL-08）。

口径：scrypt 自描述串 `scrypt$N$r$p$salt_hex$hash_hex`（DEC-20261210-98）；
hmac.compare_digest 常数时间比较；损坏串按 False 处理不崩溃；
同口令两账号 salt/hash 均不同；needs_rehash 判定存储参数是否落后于当前策略。
"""

from __future__ import annotations

import re

import pytest

from datapilot.services.password_hasher import PasswordHasher

# 测试用小参数（N=2^10）：scrypt 正确性与 N 无关，小参数让回归速度可控；
# 发布策略参数（N=2^17）由 TV-16 真机实测 + 默认参数串格式断言覆盖。
FAST = {"n": 2**10, "r": 8, "p": 1}


def test_hash_verify_roundtrip_correct_and_wrong_password() -> None:
    """TC-114-01：hash→verify 正确口令 True / 错误口令 False。"""
    hasher = PasswordHasher(**FAST)
    encoded = hasher.hash("correct-horse-battery")
    assert hasher.verify("correct-horse-battery", encoded) is True
    assert hasher.verify("correct-horse-batterY", encoded) is False
    assert hasher.verify("", encoded) is False


def test_encoded_string_matches_self_describing_format() -> None:
    """TC-114-01：自描述串格式 scrypt$N$r$p$salt_hex$hash_hex。"""
    hasher = PasswordHasher(**FAST)
    encoded = hasher.hash("p@ssword-1")
    assert re.fullmatch(r"scrypt\$1024\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{64}", encoded)


def test_default_policy_parameters_in_encoded_string() -> None:
    """TC-114-01：默认策略串参数为 N=2^17 / r=8 / p=1（DEC-20261210-98）。"""
    encoded = PasswordHasher().hash("p@ssword-1")
    assert re.fullmatch(r"scrypt\$131072\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{64}", encoded)


@pytest.mark.parametrize(
    "encoded",
    [
        "",
        "not-a-hash",
        "scrypt",
        "scrypt$1024$8$1$zz$zz",  # 非法十六进制
        "scrypt$1024$8$1$abcd",  # 截断（缺 hash 段）
        "bcrypt$1024$8$1$" + "a" * 32 + "$" + "b" * 64,  # 错误算法前缀
        "scrypt$1024$8$1$" + "a" * 32 + "$" + "b" * 63,  # hash 长度不足
    ],
)
def test_verify_returns_false_on_malformed_strings(encoded: str) -> None:
    """TC-114-02：串损坏/篡改/截断按 False 处理，不崩溃不抛异常。"""
    hasher = PasswordHasher(**FAST)
    assert hasher.verify("p@ssword-1", encoded) is False


def test_verify_rejects_tampered_hash_segment() -> None:
    """TC-114-02：hash 段被篡改 → False。"""
    hasher = PasswordHasher(**FAST)
    encoded = hasher.hash("p@ssword-1")
    scheme, n, r, p, salt_hex, hash_hex = encoded.split("$")
    tampered = "$".join((scheme, n, r, p, salt_hex, ("0" if hash_hex[0] != "0" else "1") + hash_hex[1:]))
    assert hasher.verify("p@ssword-1", tampered) is False


def test_same_password_yields_distinct_salt_and_hash() -> None:
    """TC-114-03：同口令两次 hash → salt/hash 段均不同（TC-COL-08）。"""
    hasher = PasswordHasher(**FAST)
    first = hasher.hash("same-password-1").split("$")
    second = hasher.hash("same-password-1").split("$")
    assert first[4] != second[4]  # salt 不同
    assert first[5] != second[5]  # hash 不同
    assert first != second


def test_needs_rehash_detects_outdated_parameters() -> None:
    """TC-114-04：存储串参数 ≠ 当前策略 → True；一致 → False；损坏 → True。"""
    old = PasswordHasher(**FAST)
    current = PasswordHasher(n=2**11, r=8, p=1)
    old_encoded = old.hash("p@ssword-1")
    assert current.needs_rehash(old_encoded) is True
    assert current.needs_rehash(current.hash("p@ssword-1")) is False
    assert current.needs_rehash("garbage") is True
