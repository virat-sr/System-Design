"""
Snowflake ID Generator — copied from unique-id-generator/snowflake_gen.py
Kept local so this topic is self-contained and runnable without sibling imports.
"""
import time
import threading


CUSTOM_EPOCH = 1577836800000  # Jan 1, 2020 00:00:00 UTC (ms)

TIMESTAMP_BITS = 41
DATACENTER_BITS = 5
MACHINE_BITS = 5
SEQUENCE_BITS = 12

MAX_DATACENTER_ID = (1 << DATACENTER_BITS) - 1
MAX_MACHINE_ID = (1 << MACHINE_BITS) - 1
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1

MACHINE_SHIFT = SEQUENCE_BITS
DATACENTER_SHIFT = MACHINE_SHIFT + MACHINE_BITS
TIMESTAMP_SHIFT = DATACENTER_SHIFT + DATACENTER_BITS


def current_time_ms():
    return int(time.time() * 1000)


class SnowflakeGenerator:
    def __init__(self, datacenter_id=0, machine_id=1):
        if not (0 <= datacenter_id <= MAX_DATACENTER_ID):
            raise ValueError(f"datacenter_id must be 0-{MAX_DATACENTER_ID}")
        if not (0 <= machine_id <= MAX_MACHINE_ID):
            raise ValueError(f"machine_id must be 0-{MAX_MACHINE_ID}")
        self.datacenter_id = datacenter_id
        self.machine_id = machine_id
        self.sequence = 0
        self.last_timestamp = -1
        self.lock = threading.Lock()

    def generate(self):
        with self.lock:
            now = current_time_ms() - CUSTOM_EPOCH
            if now < self.last_timestamp:
                raise RuntimeError(f"Clock moved backward by {self.last_timestamp - now}ms")
            if now == self.last_timestamp:
                self.sequence = (self.sequence + 1) & MAX_SEQUENCE
                if self.sequence == 0:
                    while now <= self.last_timestamp:
                        now = current_time_ms() - CUSTOM_EPOCH
            else:
                self.sequence = 0
            self.last_timestamp = now
            return (
                (now << TIMESTAMP_SHIFT)
                | (self.datacenter_id << DATACENTER_SHIFT)
                | (self.machine_id << MACHINE_SHIFT)
                | self.sequence
            )

    @staticmethod
    def decompose(snowflake_id):
        timestamp = (snowflake_id >> TIMESTAMP_SHIFT) + CUSTOM_EPOCH    
        return {
            "id": snowflake_id,
            "timestamp_ms": timestamp,
            "datacenter": (snowflake_id >> DATACENTER_SHIFT) & MAX_DATACENTER_ID,
            "machine": (snowflake_id >> MACHINE_SHIFT) & MAX_MACHINE_ID,
            "sequence": snowflake_id & MAX_SEQUENCE,
        }
