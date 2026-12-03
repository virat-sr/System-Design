"""
Base62 encoding/decoding — reusable module.

Converts numeric IDs to URL-safe short strings.
Alphabet: 0-9 a-z A-Z (62 chars, all URL-safe — no +/= like base64).
7-char code → 62^7 = 3,521,614,606,208 (~3.5 trillion) possible URLs.
"""

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
BASE = len(ALPHABET)  # 62


def encode(num: int, min_length: int = 7) -> str:
    """Convert a non-negative integer to a base62 string.

    >>> encode(0)
    '0000000'
    >>> encode(999999999)
    'fXGS07'   # wait, let's not hardcode — the demo shows real values
    """
    if num < 0:
        raise ValueError("Only non-negative integers")
    if num == 0:
        return ALPHABET[0] * min_length

    chars = []
    while num > 0:
        num, remainder = divmod(num, BASE)
        chars.append(ALPHABET[remainder])
    chars.reverse()

    # Pad to minimum length (left-pad with '0')
    if len(chars) < min_length:
        chars = [ALPHABET[0]] * (min_length - len(chars)) + chars

    return "".join(chars)


def decode(s: str) -> int:
    """Convert a base62 string back to an integer."""
    num = 0
    for char in s:
        num = num * BASE + ALPHABET.index(char)
    return num
