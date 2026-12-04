"""
URL Shortener — Self-Check Tests

Runs with: python test_shortener.py  (no framework needed)
"""
from base62 import encode, decode, BASE
from snowflake_gen import SnowflakeGenerator


def test_base62_roundtrip():
    """Encode → decode should return the original number."""
    for n in [0, 1, 61, 62, 999, 123456789, BASE**7 - 1]:
        assert decode(encode(n)) == n, f"Roundtrip failed for {n}"
    # Snowflake IDs
    gen = SnowflakeGenerator()
    for _ in range(1000):
        sid = gen.generate()
        assert decode(encode(sid)) == sid


def test_base62_min_length():
    """Codes should be padded to minimum 7 chars."""
    assert len(encode(0)) == 7
    assert len(encode(1)) == 7
    assert len(encode(BASE - 1)) == 7


def test_base62_negative_rejects():
    """Negative numbers should raise ValueError."""
    try:
        encode(-1)
        assert False, "Should have raised ValueError"
    except ValueError:
        pass


def test_shortener_create_resolve():
    """Create a URL, resolve it, get the same URL back."""
    from importlib import import_module
    mod = import_module("02_shortener")
    s = mod.URLShortener()
    code = s.create("https://example.com/test")
    assert s.resolve(code) == "https://example.com/test"
    assert s.resolve("ZZZZZZZ") is None


def test_no_deduplication():
    """Same long URL should produce different short codes."""
    from importlib import import_module
    mod = import_module("02_shortener")
    s = mod.URLShortener()
    c1 = s.create("https://example.com/same")
    c2 = s.create("https://example.com/same")
    assert c1 != c2, "Should generate different codes for same URL"


if __name__ == "__main__":
    tests = [
        test_base62_roundtrip,
        test_base62_min_length,
        test_base62_negative_rejects,
        test_shortener_create_resolve,
        test_no_deduplication,
    ]
    for t in tests:
        t()
        print(f"  ✓ {t.__name__}")
    print(f"\n  All {len(tests)} tests passed ✓")
