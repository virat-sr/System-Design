"""
Test suite for Snowflake ID Generator.

Run: python -m pytest test_snowflake.py -v
  or: python test_snowflake.py  (runs without pytest too)

Each test proves one property of the system:
  1. Basic generation works
  2. IDs are globally unique
  3. IDs are time-sorted (k-sortable)
  4. Decompose recovers the original parts
  5. Thread safety — no duplicates under contention
  6. Clock backward detection
  7. Sequence overflow — waits for next ms
  8. Invalid datacenter/machine IDs rejected
  9. Two "machines" never collide even at same millisecond
"""
import threading
import time
from unittest.mock import patch

from snowflake_gen import (
    SnowflakeGenerator,
    CUSTOM_EPOCH,
    MAX_SEQUENCE,
    MAX_DATACENTER_ID,
    MAX_MACHINE_ID,
)


# ---- 1. Basic generation ----

def test_generates_positive_integer():
    gen = SnowflakeGenerator(0, 0)
    id_ = gen.generate()
    assert isinstance(id_, int)
    assert id_ > 0
    # Must fit in 64 bits (sign bit is 0)
    assert id_.bit_length() <= 63


# ---- 2. Uniqueness ----

def test_10k_ids_all_unique():
    gen = SnowflakeGenerator(1, 1)
    ids = [gen.generate() for _ in range(10_000)]
    assert len(set(ids)) == 10_000, "Duplicate ID found!"


# ---- 3. Sortability (k-sorted) ----

def test_ids_are_ascending():
    """IDs from one machine must be strictly increasing."""
    gen = SnowflakeGenerator(1, 7)
    ids = [gen.generate() for _ in range(5_000)]
    for i in range(len(ids) - 1):
        assert ids[i] < ids[i + 1], f"ID {i} >= ID {i+1}: {ids[i]} >= {ids[i+1]}"


# ---- 4. Decompose round-trip ----

def test_decompose_recovers_parts():
    gen = SnowflakeGenerator(datacenter_id=3, machine_id=15)
    id_ = gen.generate()
    parts = SnowflakeGenerator.decompose(id_)

    assert parts["datacenter"] == 3
    assert parts["machine"] == 15
    assert parts["sequence"] >= 0
    # Timestamp should be within last 2 seconds
    now_ms = int(time.time() * 1000)
    assert abs(parts["timestamp_ms"] - now_ms) < 2000


# ---- 5. Thread safety ----

def test_thread_safety_40k_ids():
    """4 threads x 10,000 IDs on same generator = 0 duplicates."""
    gen = SnowflakeGenerator(1, 1)
    results = []
    lock = threading.Lock()

    def worker():
        local = [gen.generate() for _ in range(10_000)]
        with lock:
            results.extend(local)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 40_000
    assert len(set(results)) == 40_000, "Thread safety broken — duplicates found!"


# ---- 6. Clock backward detection ----

def test_clock_backward_raises():
    """If system clock jumps backward, generator must refuse."""
    gen = SnowflakeGenerator(1, 1)
    gen.generate()  # sets last_timestamp

    # Simulate clock going backward by 10ms
    fake_time = (gen.last_timestamp + CUSTOM_EPOCH - 10) / 1000

    try:
        with patch("snowflake_gen.current_time_ms", return_value=int(fake_time * 1000)):
            gen.generate()
        assert False, "Should have raised RuntimeError"
    except RuntimeError as e:
        assert "Clock moved backward" in str(e)


# ---- 7. Sequence overflow ----

def test_sequence_overflow_waits():
    """When sequence hits 4095, generator should wait for next ms."""
    gen = SnowflakeGenerator(1, 1)

    # Force sequence to max
    gen.generate()
    gen.sequence = MAX_SEQUENCE

    # Next call should still work (waits for next ms)
    id_ = gen.generate()
    assert id_ > 0
    # Sequence should have reset
    assert gen.sequence == 0


# ---- 8. Validation ----

def test_invalid_datacenter_rejected():
    try:
        SnowflakeGenerator(datacenter_id=32, machine_id=0)  # max is 31
        assert False, "Should have raised ValueError"
    except ValueError:
        pass


def test_invalid_machine_rejected():
    try:
        SnowflakeGenerator(datacenter_id=0, machine_id=-1)
        assert False, "Should have raised ValueError"
    except ValueError:
        pass


# ---- 9. Two machines never collide ----

def test_two_machines_no_collision():
    """Two generators with different machine_id produce disjoint ID sets."""
    gen_a = SnowflakeGenerator(datacenter_id=1, machine_id=7)
    gen_b = SnowflakeGenerator(datacenter_id=1, machine_id=12)

    ids_a = set(gen_a.generate() for _ in range(5_000))
    ids_b = set(gen_b.generate() for _ in range(5_000))

    overlap = ids_a & ids_b
    assert len(overlap) == 0, f"Collision! {len(overlap)} shared IDs between machines"


# ==================== Run without pytest ====================
if __name__ == "__main__":
    tests = [
        (test_generates_positive_integer, "Generates positive 64-bit int"),
        (test_10k_ids_all_unique, "10,000 IDs all unique"),
        (test_ids_are_ascending, "IDs are strictly ascending"),
        (test_decompose_recovers_parts, "Decompose recovers dc/machine/seq"),
        (test_thread_safety_40k_ids, "Thread safety: 40K IDs, 0 dupes"),
        (test_clock_backward_raises, "Clock backward raises error"),
        (test_sequence_overflow_waits, "Sequence overflow waits for next ms"),
        (test_invalid_datacenter_rejected, "Invalid datacenter rejected"),
        (test_invalid_machine_rejected, "Invalid machine rejected"),
        (test_two_machines_no_collision, "Two machines never collide"),
    ]

    passed = 0
    failed = 0
    for fn, name in tests:
        try:
            fn()
            print(f"  PASS  {name}")
            passed += 1
        except Exception as e:
            print(f"  FAIL  {name}: {e}")
            failed += 1

    print(f"\n{passed} passed, {failed} failed out of {len(tests)}")
