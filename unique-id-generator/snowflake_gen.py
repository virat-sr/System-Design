"""
Step 7: Snowflake ID Generator

Bit layout (64 bits total):
  [1 sign=0] [41 timestamp] [5 datacenter] [5 machine] [12 sequence]

Run: python 02_snowflake.py
"""
import time
import threading


# Custom epoch: Jan 1, 2020 00:00:00 UTC (in milliseconds)
# Why custom? Unix epoch (1970) wastes 50 years of bit space.
CUSTOM_EPOCH = 1577836800000

# Bit lengths
TIMESTAMP_BITS = 41
DATACENTER_BITS = 5
MACHINE_BITS = 5
SEQUENCE_BITS = 12

# Max values (derived from bit lengths)
MAX_DATACENTER_ID = (1 << DATACENTER_BITS) - 1   # 31
MAX_MACHINE_ID = (1 << MACHINE_BITS) - 1          # 31
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1           # 4095

# Bit shift positions — how far left to push each part
# Think of it like: timestamp sits at the top, then dc, then machine, then sequence at bottom
MACHINE_SHIFT = SEQUENCE_BITS                      # 12
DATACENTER_SHIFT = MACHINE_SHIFT + MACHINE_BITS    # 17
TIMESTAMP_SHIFT = DATACENTER_SHIFT + DATACENTER_BITS  # 22


def current_time_ms():
    """Current time in milliseconds."""
    return int(time.time() * 1000)


class SnowflakeGenerator:
    def __init__(self, datacenter_id, machine_id):
        # --- Validation ---
        if datacenter_id < 0 or datacenter_id > MAX_DATACENTER_ID:
            raise ValueError(f"datacenter_id must be 0-{MAX_DATACENTER_ID}")
        if machine_id < 0 or machine_id > MAX_MACHINE_ID:
            raise ValueError(f"machine_id must be 0-{MAX_MACHINE_ID}")

        self.datacenter_id = datacenter_id
        self.machine_id = machine_id

        # ----- YOUR CODE HERE -----
        # Initialize the two RAM variables we discussed:
        # 1. sequence counter (starts at 0)
        # 2. last_timestamp (starts at -1, meaning "no ID generated yet")
        # Also: a lock for thread safety (threading.Lock())

        self.sequence = 0
        self.last_timestamp = -1
        self.lock = threading.Lock()
        # ----- END YOUR CODE -----

    def generate(self):
        """Generate a unique 64-bit Snowflake ID."""
        with self.lock:
            now = current_time_ms() - CUSTOM_EPOCH

            # ----- YOUR CODE HERE -----
            # Handle 3 cases:
            #
            # Case 1: Clock went BACKWARD (now < last_timestamp)
            #   - This is dangerous! Could cause duplicate IDs.
            #   - Raise an exception. Let the caller retry.
            #
            # Case 2: Same millisecond as last call (now == last_timestamp)
            #   - Increment sequence
            #   - But what if sequence > MAX_SEQUENCE (4095)?
            #     That means 4096 IDs already generated this ms.
            #     Wait until next millisecond. (hint: while loop)
            #
            # Case 3: New millisecond (now > last_timestamp)
            #   - Reset sequence to 0
            #
            # After handling cases, update last_timestamp = now

            if now < self.last_timestamp:
                raise RuntimeError(
                    f"Clock moved backward! Refusing to generate ID. "
                    f"Backward by {self.last_timestamp - now}ms"
                )

            if now == self.last_timestamp:
                self.sequence = (self.sequence + 1) & MAX_SEQUENCE
                if self.sequence == 0:
                    # Overflow! 4096 IDs already this ms. Wait for next ms.
                    while now <= self.last_timestamp:
                        now = current_time_ms() - CUSTOM_EPOCH
            else:
                self.sequence = 0

            self.last_timestamp = now
            # ----- END YOUR CODE -----

            # ----- YOUR CODE HERE -----
            # Compose the 64-bit ID using bitwise OR and left shifts:
            #   timestamp goes at position TIMESTAMP_SHIFT (22 bits from right)
            #   datacenter goes at position DATACENTER_SHIFT (17 bits from right)
            #   machine goes at position MACHINE_SHIFT (12 bits from right)
            #   sequence stays at position 0 (rightmost)
            #
            # Formula: (timestamp << 22) | (dc << 17) | (machine << 12) | sequence

            snowflake_id = (
                (now << TIMESTAMP_SHIFT)
                | (self.datacenter_id << DATACENTER_SHIFT)
                | (self.machine_id << MACHINE_SHIFT)
                | self.sequence
            )
            # ----- END YOUR CODE -----

            return snowflake_id

    @staticmethod
    def decompose(snowflake_id):
        """Break a Snowflake ID back into its parts. Useful for debugging."""
        timestamp = (snowflake_id >> TIMESTAMP_SHIFT) + CUSTOM_EPOCH
        datacenter = (snowflake_id >> DATACENTER_SHIFT) & MAX_DATACENTER_ID
        machine = (snowflake_id >> MACHINE_SHIFT) & MAX_MACHINE_ID
        sequence = snowflake_id & MAX_SEQUENCE

        return {
            "id": snowflake_id,
            "timestamp_ms": timestamp,
            "time_human": time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(timestamp / 1000)
            ),
            "datacenter": datacenter,
            "machine": machine,
            "sequence": sequence,
        }


# ==================== DEMO ====================
if __name__ == "__main__":
    gen = SnowflakeGenerator(datacenter_id=1, machine_id=7)

    # --- Generate a few IDs and decompose them ---
    print("=== Single ID generation ===\n")
    for i in range(5):
        id_ = gen.generate()
        parts = SnowflakeGenerator.decompose(id_)
        print(f"  ID: {id_:<22} | time: {parts['time_human']} | "
              f"dc: {parts['datacenter']} | machine: {parts['machine']} | "
              f"seq: {parts['sequence']}")

    # --- Prove uniqueness: generate 10,000 IDs ---
    print("\n=== Uniqueness test: 10,000 IDs ===\n")
    ids = [gen.generate() for _ in range(10_000)]
    unique = len(set(ids))
    print(f"  Generated: {len(ids):,}")
    print(f"  Unique:    {unique:,}")
    print(f"  Duplicates: {len(ids) - unique}")

    # --- Prove sortability ---
    print("\n=== Sortability test ===\n")
    is_sorted = all(ids[i] < ids[i+1] for i in range(len(ids)-1))
    print(f"  All IDs in ascending order: {is_sorted}")

    # --- Thread safety test ---
    print("\n=== Thread safety: 4 threads x 10,000 IDs ===\n")
    results = []
    lock = threading.Lock()

    def worker():
        local_ids = [gen.generate() for _ in range(10_000)]
        with lock:
            results.extend(local_ids)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    total = len(results)
    unique_total = len(set(results))
    print(f"  Total generated: {total:,}")
    print(f"  Unique:          {unique_total:,}")
    print(f"  Duplicates:      {total - unique_total}")
    print(f"  Thread-safe:     {total == unique_total}")
