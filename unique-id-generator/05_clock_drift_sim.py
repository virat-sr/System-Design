"""
Step 11: Clock Drift Simulation — what happens when NTP adjusts the clock backward?

Background — why clocks go backward:

  Every server has a hardware clock. It drifts — maybe 1-2 seconds per day.
  NTP (Network Time Protocol) periodically syncs it with a time server.

  Two ways NTP corrects your clock:

  1. SLEW (gentle): Your clock is 20ms ahead? NTP slows it down slightly
     for a few minutes until it catches up. No jump. No problem for Snowflake.

  2. STEP (harsh): Your clock is 500ms behind? NTP jumps it forward instantly.
     Or worse — your clock is 500ms AHEAD? NTP jumps it BACKWARD.
     Backward jump = Snowflake's nightmare. Same timestamp could repeat.

  When does a backward step happen?
    - NTP configured in "step" mode (common on boot)
    - VM pause/resume: VM freezes for 2 seconds, clock jumps back on resume
    - Manual clock adjustment by an admin
    - Leap second (rare, once every few years)

Run: python 05_clock_drift_sim.py
"""
import time
from snowflake_gen import SnowflakeGenerator, CUSTOM_EPOCH


class MockClock:
    """
    A fake clock we can control — jump forward, jump backward.
    Replaces the real system clock for testing.

    Why mock?
      We can't actually change your system clock (needs admin, affects everything).
      Instead, we wrap time.time() and add an offset.

      Real clock says 10:30:00.500 + our offset of -5ms = 10:30:00.495
      From the generator's perspective, time went backward.
    """

    def __init__(self):
        self.real_start = time.time()
        self.offset_ms = 0  # positive = future, negative = past

    def now_ms(self):
        # Real time + our artificial offset
        return int(time.time() * 1000) + self.offset_ms

    def jump_backward(self, ms):
        """Simulate NTP jumping clock backward."""
        self.offset_ms -= ms
        # offset_ms is now negative = clock appears to be in the past
        print(f"  [CLOCK] Jumped BACKWARD by {ms}ms (simulating NTP correction)")

    def jump_forward(self, ms):
        """Simulate time passing or clock correction forward."""
        self.offset_ms += ms
        print(f"  [CLOCK] Jumped FORWARD by {ms}ms")


class TestableSnowflake(SnowflakeGenerator):
    """
    Snowflake generator that uses our mock clock instead of real time.

    This is a common testing pattern called "dependency injection":
      - Production code calls time.time() (real clock)
      - Test code injects a mock clock we control
      - Same logic, but we can simulate impossible scenarios

    We inherit from SnowflakeGenerator and override just the time source.
    super().__init__() calls the parent's __init__ — sets up sequence,
    last_timestamp, lock, etc. We just add our own clock on top.
    """

    def __init__(self, dc, machine, clock):
        super().__init__(dc, machine)
        # super() = "call the parent class's __init__"
        # This sets up self.sequence, self.last_timestamp, self.lock
        # We only add self.clock — everything else is inherited.
        self.clock = clock

    def _current_time_ms(self):
        return self.clock.now_ms()

    def generate(self):
        """
        Same logic as parent's generate(), but reads from mock clock.

        We override (rewrite) the entire generate() method because
        the parent's generate() calls current_time_ms() which we can't
        easily hook into. In a real codebase, you'd make the time source
        a constructor parameter instead of overriding the whole method.
        """
        with self.lock:
            now = self._current_time_ms() - CUSTOM_EPOCH

            # THE KEY CHECK: is current time BEFORE our last generated timestamp?
            # If yes, the clock went backward. Any ID we generate could collide
            # with an ID we already generated (same timestamp + same sequence).
            if now < self.last_timestamp:
                raise RuntimeError(
                    f"Clock moved backward! "
                    f"Last={self.last_timestamp}, Now={now}, "
                    f"Drift={self.last_timestamp - now}ms"
                )

            if now == self.last_timestamp:
                # & 4095 is the same as % 4096 but faster.
                # It works because 4096 is a power of 2 (2^12).
                # For powers of 2: x & (n-1) == x % n
                # Example: 4096 & 4095 = 0 (overflow, wrapped to 0)
                #          4095 & 4095 = 4095 (max sequence)
                #          3    & 4095 = 3 (no change, within range)
                self.sequence = (self.sequence + 1) & 4095
                if self.sequence == 0:
                    # Wrapped to 0 means we've used all 4096 sequences this ms.
                    # Spin-wait: keep checking the clock until a new ms arrives.
                    # This is a "busy wait" — CPU spins doing nothing.
                    # Wasteful? Yes. But only lasts <1ms. For ID generation
                    # at this throughput, it's the simplest correct approach.
                    while now <= self.last_timestamp:
                        now = self._current_time_ms() - CUSTOM_EPOCH
            else:
                self.sequence = 0

            self.last_timestamp = now

            return (
                (now << 22)
                | (self.datacenter_id << 17)
                | (self.machine_id << 12)
                | self.sequence
            )


if __name__ == "__main__":

    # === Scenario 1: Normal operation (baseline) ===
    print("=== Scenario 1: Normal operation ===\n")
    clock = MockClock()
    gen = TestableSnowflake(1, 7, clock)

    ids = []
    for i in range(5):
        id_ = gen.generate()
        ids.append(id_)
        print(f"  ID #{i+1}: {id_}")

    print(f"\n  All ascending: {all(ids[i] < ids[i+1] for i in range(len(ids)-1))}")
    # all() returns True if EVERY element is True.
    # We're checking: is each ID strictly less than the next one?
    # This proves sortability.

    # === Scenario 2: Clock jumps backward — the dangerous case ===
    print("\n=== Scenario 2: NTP jumps clock backward by 5ms ===\n")
    clock.jump_backward(5)
    # Now: real clock says 10:30:00.600, but our mock says 10:30:00.595
    # Last generated timestamp was at ~10:30:00.600
    # So now < last_timestamp → backward drift detected!

    try:
        id_ = gen.generate()
        print(f"  Generated ID: {id_}  <-- THIS SHOULD NOT HAPPEN")
    except RuntimeError as e:
        print(f"  CAUGHT: {e}")
        print(f"  Generator correctly refused to create a potentially duplicate ID.")
        # WHY refuse instead of just generating anyway?
        # If we generated with the old timestamp, the new ID could have
        # the same (timestamp, dc, machine, sequence) as a PREVIOUS ID.
        # That's a duplicate. In a database, that's a primary key violation.
        # In an order system, that's two orders with the same ID.
        # Refusing is the SAFE choice — better to fail one request than
        # corrupt data.

    # === Scenario 3: Recovery — clock catches up ===
    print("\n=== Scenario 3: Recovery strategies ===\n")

    print("  Strategy A: Just wait for the clock to catch up")
    clock.jump_forward(10)
    # We jumped back 5ms, now forward 10ms = net +5ms ahead of where we were.
    # Now > last_timestamp again → safe to generate.
    try:
        id_ = gen.generate()
        print(f"  Generated ID: {id_}  -- back in business!\n")
    except RuntimeError as e:
        print(f"  Still failing: {e}\n")

    # In production, small drifts (1-5ms) self-heal within milliseconds.
    # The generator throws an error, the caller retries after a brief sleep,
    # and by then the real clock has moved past the last_timestamp.

    # === Scenario 4: Large drift (VM pause/resume) ===
    print("=== Scenario 4: Large backward jump (VM pause, 500ms) ===\n")
    # This simulates: your cloud VM gets paused by the hypervisor for 500ms
    # (another VM needed the CPU, or live migration happened).
    # When your VM resumes, the clock jumps backward because the hardware
    # clock kept ticking but your VM's clock froze.
    for _ in range(3):
        gen.generate()

    clock.jump_backward(500)
    try:
        gen.generate()
    except RuntimeError as e:
        print(f"  CAUGHT: {e}")
        print(f"  A 500ms backward jump is serious.")
        print(f"  Options:")
        print(f"    1. Alert ops team, wait for manual resolution")
        print(f"    2. Spin-wait 500ms (blocks all ID generation on this machine)")
        print(f"    3. Switch to a backup generator with different machine_id")
        print(f"    4. Use a 'borrow from future' trick — advance last_timestamp")
        print(f"       and eat into sequence space. Risky, reduces throughput.")

    # === Summary ===
    print("\n=== Clock Drift Summary ===\n")
    print("  Small drift (<5ms):  NTP usually SLEWS (adjusts rate gradually).")
    print("                       No jump at all. Snowflake never notices.")
    print("")
    print("  Medium drift (5-50ms): NTP STEPPED the clock backward.")
    print("                         Generator detects it, raises error.")
    print("                         Self-heals in a few milliseconds as")
    print("                         real clock catches up to last_timestamp.")
    print("")
    print("  Large drift (>100ms):  VM pause/resume or hardware issue.")
    print("                         Needs ops intervention or failover to")
    print("                         backup generator with different machine_id.")
    print("")
    print("  Production best practice:")
    print("    Linux: use CLOCK_MONOTONIC — NTP adjusts the RATE of the clock")
    print("    instead of jumping it. Backward jumps become impossible except")
    print("    on VM pause/resume (which is an infrastructure problem, not an")
    print("    application problem).")
    print("")
    print("    Python: time.monotonic() gives you this. But Snowflake needs")
    print("    wall-clock time (for the timestamp to mean something), so most")
    print("    implementations use time.time() and handle backward jumps.")
