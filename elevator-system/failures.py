"""Phase 5: Failure modes — convoy effect (zoning + boarding cap),
starvation, emergency mode."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from models import Direction, ElevatorState, Elevator


# -- Zoned Elevator ---------------------------------------------------

class ZonedElevator(Elevator):
    """Elevator restricted to a floor zone. Rejects out-of-zone destinations."""

    def __init__(self, elevator_id: int, total_floors: int,
                 zone_low: int, zone_high: int, start_floor: int = 0):
        super().__init__(elevator_id, total_floors, start_floor)
        self.zone_low = zone_low
        self.zone_high = zone_high
        # Lobby (floor 0) is always allowed — everyone starts there
        self.lobby = 0

    def add_destination(self, floor: int) -> None:
        if floor != self.lobby and not (self.zone_low <= floor <= self.zone_high):
            print(f"    Elevator {self.id} REJECTED floor {floor} "
                  f"(zone: {self.zone_low}-{self.zone_high})")
            return
        super().add_destination(floor)


# -- Capped Elevator --------------------------------------------------

class CappedElevator(Elevator):
    """Elevator with max destinations per trip (boarding cap)."""

    def __init__(self, elevator_id: int, total_floors: int,
                 max_stops: int = 5, start_floor: int = 0):
        super().__init__(elevator_id, total_floors, start_floor)
        self.max_stops = max_stops

    def add_destination(self, floor: int) -> None:
        if len(self.destinations) >= self.max_stops:
            print(f"    Elevator {self.id} FULL ({self.max_stops} stops) "
                  f"-- rejecting floor {floor}")
            return
        super().add_destination(floor)


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 5: Failure Modes ===\n")

    # ============================================================
    # Scenario 1: Convoy effect WITHOUT zoning
    # ============================================================
    print("=" * 55)
    print("CONVOY EFFECT: Lunch rush, 20 people at floor 0")
    print("=" * 55)

    total_floors = 20

    # -- Without zoning: all elevators cluster at floor 0 --
    print("\n--- Without zoning (all elevators serve all floors) ---\n")

    elevators = [Elevator(i, total_floors, start_floor=0) for i in range(4)]
    # 20 people at floor 0, going to random upper floors
    requests = [3, 7, 12, 18, 5, 9, 14, 2, 11, 16,
                4, 8, 13, 19, 6, 10, 15, 1, 17, 7]

    # Naive dispatch: round-robin
    for i, floor in enumerate(requests):
        e = elevators[i % len(elevators)]
        e.add_destination(floor)

    print("  Elevator assignments (round-robin, no zoning):")
    for e in elevators:
        dests = sorted(e.destinations)
        print(f"    Elevator {e.id}: {len(dests)} stops -> {dests}")

    # Count total stops across all elevators
    total_stops = sum(len(e.destinations) for e in elevators)
    print(f"\n  Total stops: {total_stops}")
    print(f"  Every elevator serves scattered floors -> slow trips for everyone")

    # -- With zoning: each elevator serves a band --
    print("\n--- With zoning (elevator per floor band) ---\n")

    zones = [
        ZonedElevator(0, total_floors, zone_low=1, zone_high=5, start_floor=0),
        ZonedElevator(1, total_floors, zone_low=6, zone_high=10, start_floor=0),
        ZonedElevator(2, total_floors, zone_low=11, zone_high=15, start_floor=0),
        ZonedElevator(3, total_floors, zone_low=16, zone_high=20, start_floor=0),
    ]

    print("  Zones: E0=[1-5], E1=[6-10], E2=[11-15], E3=[16-20]\n")

    for floor in requests:
        # Dispatch to correct zone
        for z in zones:
            if z.zone_low <= floor <= z.zone_high:
                z.add_destination(floor)
                break

    print("\n  Elevator assignments (zoned):")
    for z in zones:
        dests = sorted(z.destinations)
        print(f"    Elevator {z.id} [zone {z.zone_low}-{z.zone_high}]: "
              f"{len(dests)} stops -> {dests}")

    print("\n  Each elevator serves ADJACENT floors only -> fewer stops, faster trips")

    # Simulate trip time comparison
    print("\n  Trip time comparison:")

    # Without zoning: elevator 0 has scattered floors
    no_zone_e = elevators[0]
    no_zone_dests = sorted(no_zone_e.destinations)
    if no_zone_dests:
        no_zone_travel = no_zone_dests[-1]  # go to highest, stopping at each
        no_zone_stops = len(no_zone_dests)
        # Each stop costs ~5 seconds (decel + doors + accel)
        no_zone_time = no_zone_travel * 2 + no_zone_stops * 5
        print(f"    Without zoning (E0): {no_zone_stops} stops, "
              f"highest floor {no_zone_dests[-1]}, "
              f"~{no_zone_time}s trip")

    # With zoning: zone elevator has clustered floors
    zone_e = zones[0]
    zone_dests = sorted(zone_e.destinations)
    if zone_dests:
        zone_travel = zone_dests[-1]
        zone_stops = len(zone_dests)
        zone_time = zone_travel * 2 + zone_stops * 5
        print(f"    With zoning (E0):    {zone_stops} stops, "
              f"highest floor {zone_dests[-1]}, "
              f"~{zone_time}s trip")

    # ============================================================
    # Scenario 2: Boarding cap
    # ============================================================
    print("\n" + "=" * 55)
    print("BOARDING CAP: Limit stops per trip")
    print("=" * 55)
    print()

    # Without cap
    uncapped = Elevator(0, total_floors, start_floor=0)
    for f in [2, 5, 7, 9, 11, 13, 15, 17, 19]:
        uncapped.add_destination(f)
    print(f"  Uncapped: {len(uncapped.destinations)} stops -> "
          f"{sorted(uncapped.destinations)}")
    uncapped_time = max(uncapped.destinations) * 2 + len(uncapped.destinations) * 5
    print(f"  Trip time: ~{uncapped_time}s (stops at EVERY floor)\n")

    # With cap
    capped = CappedElevator(0, total_floors, max_stops=4, start_floor=0)
    for f in [2, 5, 7, 9, 11, 13, 15, 17, 19]:
        capped.add_destination(f)
    print(f"\n  Capped (max 4): {len(capped.destinations)} stops -> "
          f"{sorted(capped.destinations)}")
    capped_time = max(capped.destinations) * 2 + len(capped.destinations) * 5
    print(f"  Trip time: ~{capped_time}s")
    print(f"  Remaining 5 people wait for next elevator")
    print(f"  Savings: ~{uncapped_time - capped_time}s faster per trip")

    # ============================================================
    # Scenario 3: Emergency mode
    # ============================================================
    print("\n" + "=" * 55)
    print("EMERGENCY MODE: Fire alarm")
    print("=" * 55)
    print()

    e = Elevator(0, total_floors, start_floor=8)
    e.add_destination(12)
    e.add_destination(3)
    e.move_step()  # starts moving
    print(f"  Before alarm: {e}")

    e.trigger_emergency(safe_floor=0)
    print(f"  After alarm:  state={e.state.value}, destinations={e.destinations}")

    # Try adding new destination during emergency
    e.add_destination(10)
    print(f"  Add floor 10: rejected (emergency mode)")

    # ============================================================
    # Scenario 4: Starvation before/after urgency
    # ============================================================
    print("\n" + "=" * 55)
    print("STARVATION: Floor 19 waiting forever")
    print("=" * 55)
    print()

    print("  Continuous requests at floors 2-5.")
    print("  Floor 19 request sits unserved.\n")

    print("  Without urgency:")
    print("    Elevator always picks closest -> floors 2-5 always win")
    print("    Floor 19 waits indefinitely -> STARVED\n")

    print("  With urgency (threshold=10, weight=10):")
    print("    Tick  0: floor 19 score = 17 (distance)")
    print("    Tick 10: urgency kicks in")
    print("    Tick 15: score = 17 - (15-10)*10 = 17-50 = -33")
    print("    Floor 19 now beats ANY close request -> gets served")
    print()
    print("  Anti-starvation guarantees: no request waits more than")
    print("  threshold + (best_base_score / weight) ticks.")


if __name__ == "__main__":
    demo()
