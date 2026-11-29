"""测试工具：JWT 非规范编码变体构造.

python-jose 容忍同一个令牌的多种非规范写法（验签照常通过）。安全相关测试借此构造「验签可过、
字节不同」的变体，验证认证链只认 JWS 紧凑序列的规范编码。
"""

from __future__ import annotations

import base64
import string

_B64URL_ALPHABET = string.ascii_uppercase + string.ascii_lowercase + string.digits + "-_"


def _tail_bit_sibling(token: str) -> str:
    """仅改动签名段末字符的未用尾位（解码后的签名字节不变）."""
    signature = token.rsplit(".", 1)[1]
    padding = "=" * (-len(signature) % 4)
    decoded = base64.urlsafe_b64decode(signature + padding)

    def is_sibling(char: str) -> bool:
        encoded = signature[:-1] + char + padding
        return char != signature[-1] and base64.urlsafe_b64decode(encoded) == decoded

    return f"{token[:-1]}{next(char for char in _B64URL_ALPHABET if is_sibling(char))}"


def non_canonical_variants(token: str) -> dict[str, str]:
    """构造令牌的三类非规范编码变体.

    Args:
        token: 规范编码的 JWT 紧凑序列

    Returns:
        变体名到变体令牌的映射；每个变体经 python-jose 验签照常通过，但字节表示与原令牌不同
    """
    return {
        "签名段补填充": f"{token}=",
        "签名段夹带杂质": f"{token}!!!",
        "签名段尾位变体": _tail_bit_sibling(token),
    }
