"""
URL Shortener — Self-Check Tests

Runs with: uv run python test_shortener.py  (no test framework needed)
"""
import os
import tempfile
from importlib import import_module

from base62 import encode, decode, BASE
from snowflake_gen import SnowflakeGenerator


def load_shortener():
    """Import 02_shortener with a throwaway database.

    It opens urls.db in the current directory on import, so import it
    from a temp directory, then swap in a fresh in-memory database.
    """
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            mod = import_module("02_shortener")
            mod.db.close()
        finally:
            os.chdir(cwd)
    mod.db = mod.sqlite3.connect(":memory:")
    mod.init_db(mod.db)
    return mod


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
    mod = load_shortener()
    code = mod.shorten(mod.ShortenRequest(url="https://example.com/test")).short_code
    response = mod.resolve(code)
    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/test"
    try:
        mod.resolve("ZZZZZZZ")
    except mod.HTTPException as e:
        assert e.status_code == 404
    else:
        assert False, "Unknown code should return 404"


def test_no_deduplication():
    """Same long URL should produce different short codes."""
    mod = load_shortener()
    req = mod.ShortenRequest(url="https://example.com/same")
    c1 = mod.shorten(req).short_code
    c2 = mod.shorten(req).short_code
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
