"""
Phase 1: Base62 Encoding

The "shortening" trick — there's no compression, just a change of base.
A 64-bit Snowflake ID like 834791628374016 becomes "dR3kG07" (7 chars).

Why base62 not base64?
  base64 uses +, /, = which are NOT URL-safe (need percent-encoding: %2F)
  base62 uses only 0-9, a-z, A-Z — all safe in a URL path.

Capacity: 62^7 = 3.5 trillion unique codes. Enough for decades.

Run: python 01_base62.py
"""
from base62 import encode, decode, ALPHABET, BASE
from snowflake_gen import SnowflakeGenerator


# ==================== DEMO ====================
if __name__ == "__main__":

    # --- How base62 works: same as decimal→hex, just bigger alphabet ---
    print("=== Base62 Encoding — How It Works ===\n")
    print(f"  Alphabet ({BASE} chars): {ALPHABET}")
    print(f"  7-char capacity: {BASE**7:,} (~3.5 trillion)\n")

    # Walk through one conversion step by step
    example = 1000
    print(f"  Converting {example} to base62:")
    n = example
    steps = []
    while n > 0:
        n, r = divmod(n, BASE)
        steps.append((n, r, ALPHABET[r]))
        print(f"    {n * BASE + r} ÷ 62 = {n} remainder {r} → '{ALPHABET[r]}'")
    print(f"  Result: '{encode(example)}' (padded to 7 chars)\n")

    # --- Encode some Snowflake IDs ---
    print("=== Snowflake ID → Short Code ===\n")
    gen = SnowflakeGenerator(datacenter_id=1, machine_id=7)

    for i in range(5):
        sid = gen.generate()
        code = encode(sid)
        print(f"  {sid:>22} → {code}  ({len(str(sid))} digits → {len(code)} chars)")

    # --- Round-trip proof ---
    print("\n=== Round-Trip Verification ===\n")
    test_values = [0, 1, 61, 62, 999, 123456789, BASE**7 - 1]
    all_pass = True
    for val in test_values:
        encoded = encode(val)
        decoded = decode(encoded)
        ok = "✓" if decoded == val else "✗"
        if decoded != val:
            all_pass = False
        print(f"  {ok} {val:>20} → '{encoded}' → {decoded}")

    assert all_pass, "Round-trip failed!"
    print(f"\n  All {len(test_values)} round-trips passed ✓")

    # --- Compression ratio ---
    print("\n=== Compression Ratio ===\n")
    big_id = gen.generate()
    decimal_len = len(str(big_id))
    base62_len = len(encode(big_id))
    print(f"  Snowflake ID: {big_id} ({decimal_len} chars)")
    print(f"  Base62 code:  {encode(big_id)} ({base62_len} chars)")
    print(f"  Compression:  {decimal_len} → {base62_len} chars ({100 - base62_len/decimal_len*100:.0f}% shorter)")

    # --- Self-check assertions ---
    print("\n=== Self-Check ===\n")
    assert decode(encode(0)) == 0, "Zero case failed"
    assert decode(encode(1)) == 1, "One case failed"
    assert decode(encode(BASE - 1)) == BASE - 1, "Max single digit failed"
    assert decode(encode(BASE)) == BASE, "First two-digit failed"
    assert decode(encode(BASE**7 - 1)) == BASE**7 - 1, "Max 7-char failed"
    # 10,000 random Snowflake IDs round-trip
    ids = [gen.generate() for _ in range(10_000)]
    for sid in ids:
        assert decode(encode(sid)) == sid
    print(f"  10,000 Snowflake ID round-trips passed ✓")
    print("  All edge cases passed ✓")
