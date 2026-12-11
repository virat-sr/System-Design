"""Phase 2: Scheduling strategies — FCFS, SCAN, LOOK.

Each strategy answers: given an elevator's current floor, direction,
and set of destinations, what is the next floor to visit?
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from typing import Protocol, Optional
from models import Direction, ElevatorState


class SchedulingStrategy(Protocol):
    """Interface for elevator scheduling. Strategy pattern."""

    def next_destination(
        self,
        current_floor: int,
        direction: Direction,
        destinations: set[int],
        total_floors: int,
    ) -> Optional[int]:
        """Return the next floor to visit, or None if no destinations."""
        ...


# -- Strategy 1: FCFS (First Come First Served) ----------------------

class FCFSStrategy:
    """Serve destinations in the order they were added. Naive baseline.

    Problem: causes zig-zag bouncing between floors.
    We use a list to preserve insertion order.
    """

    def __init__(self):
        self._order: list[int] = []

    def add_in_order(self, floor: int) -> None:
        """Track insertion order (FCFS needs this, others don't)."""
        if floor not in self._order:
            self._order.append(floor)

    def remove_from_order(self, floor: int) -> None:
        if floor in self._order:
            self._order.remove(floor)

    def next_destination(
        self,
        current_floor: int,
        direction: Direction,
        destinations: set[int],
        total_floors: int,
    ) -> Optional[int]:
        # Clean up stale entries
        self._order = [f for f in self._order if f in destinations]
        if not self._order:
            return None
        return self._order[0]  # first-in, first-served


# -- Strategy 2: SCAN ------------------------------------------------

class SCANStrategy:
    """Disk-head SCAN: sweep to building extreme, then reverse.

    Better than FCFS (no zig-zag), but wastes floors sweeping
    to extremes when no one is waiting there.
    """

    def next_destination(
        self,
        current_floor: int,
        direction: Direction,
        destinations: set[int],
        total_floors: int,
    ) -> Optional[int]:
        if not destinations:
            return None

        if direction == Direction.UP:
            # Floors ahead in UP direction
            ahead = sorted(f for f in destinations if f > current_floor)
            if ahead:
                return ahead[0]
            # No more ahead — SCAN goes to building extreme first
            # Then returns the highest destination below
            # We signal "go to extreme" by returning total_floors - 1
            if current_floor < total_floors - 1:
                return total_floors - 1  # sweep to top extreme
            # Already at extreme, reverse
            below = sorted((f for f in destinations if f <= current_floor), reverse=True)
            return below[0] if below else None
        else:
            ahead = sorted((f for f in destinations if f < current_floor), reverse=True)
            if ahead:
                return ahead[0]
            # Sweep to bottom extreme
            if current_floor > 0:
                return 0
            above = sorted(f for f in destinations if f >= current_floor)
            return above[0] if above else None


# -- Strategy 3: LOOK ------------------------------------------------

class LOOKStrategy:
    """LOOK: like SCAN but reverses at farthest request, not building extreme.

    No empty sweeps. The standard real-world elevator algorithm.
    """

    def next_destination(
        self,
        current_floor: int,
        direction: Direction,
        destinations: set[int],
        total_floors: int,
    ) -> Optional[int]:
        if not destinations:
            return None

        if direction == Direction.UP:
            ahead = sorted(f for f in destinations if f > current_floor)
            if ahead:
                return ahead[0]
            # No more UP destinations — LOOK reversal
            behind = sorted((f for f in destinations if f <= current_floor), reverse=True)
            return behind[0] if behind else None
        else:
            ahead = sorted((f for f in destinations if f < current_floor), reverse=True)
            if ahead:
                return ahead[0]
            # No more DOWN destinations — LOOK reversal
            behind = sorted(f for f in destinations if f >= current_floor)
            return behind[0] if behind else None


# -- Simulation engine ------------------------------------------------

def simulate(strategy_name: str, strategy, start_floor: int,
             destinations: list[int], total_floors: int) -> int:
    """Run a single-elevator simulation. Returns total floors traveled."""
    current = start_floor
    direction = Direction.UP
    dest_set = set(destinations)
    path = [current]
    total_travel = 0

    # For FCFS, track insertion order
    if isinstance(strategy, FCFSStrategy):
        for d in destinations:
            strategy.add_in_order(d)

    tick = 0
    max_ticks = total_floors * len(destinations) * 2  # safety limit

    while dest_set and tick < max_ticks:
        next_floor = strategy.next_destination(current, direction, dest_set, total_floors)
        if next_floor is None:
            break

        travel = abs(next_floor - current)
        total_travel += travel

        # Update direction based on movement
        if next_floor > current:
            direction = Direction.UP
        elif next_floor < current:
            direction = Direction.DOWN

        current = next_floor
        path.append(current)
        dest_set.discard(current)

        if isinstance(strategy, FCFSStrategy):
            strategy.remove_from_order(current)

        tick += 1

    path_str = " -> ".join(str(f) for f in path)
    print(f"  {strategy_name:5s}: {path_str}")
    print(f"         Total travel: {total_travel} floors\n")
    return total_travel


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 2: Scheduling Strategies ===\n")

    total_floors = 15
    start = 7
    destinations = [12, 3, 9, 1]  # arrival order matters for FCFS

    print(f"Building: {total_floors} floors (0-{total_floors - 1})")
    print(f"Elevator at floor {start}, going UP")
    print(f"Destinations (arrival order): {destinations}\n")

    results = {}

    # FCFS
    results["FCFS"] = simulate("FCFS", FCFSStrategy(), start, destinations, total_floors)

    # SCAN
    results["SCAN"] = simulate("SCAN", SCANStrategy(), start, destinations, total_floors)

    # LOOK
    results["LOOK"] = simulate("LOOK", LOOKStrategy(), start, destinations, total_floors)

    # Comparison
    print("--- Comparison ---")
    print(f"  FCFS: {results['FCFS']} floors (baseline)")
    print(f"  SCAN: {results['SCAN']} floors (saves {results['FCFS'] - results['SCAN']} vs FCFS)")
    print(f"  LOOK: {results['LOOK']} floors (saves {results['FCFS'] - results['LOOK']} vs FCFS)")

    # Second scenario — where SCAN vs LOOK difference is dramatic
    print("\n\n=== Scenario 2: SCAN waste exposed ===\n")
    start2 = 3
    dest2 = [5, 7, 1]
    print(f"Elevator at floor {start2}, going UP")
    print(f"Destinations: {dest2}")
    print(f"Building: {total_floors} floors\n")

    r2 = {}
    r2["FCFS"] = simulate("FCFS", FCFSStrategy(), start2, dest2, total_floors)
    r2["SCAN"] = simulate("SCAN", SCANStrategy(), start2, dest2, total_floors)
    r2["LOOK"] = simulate("LOOK", LOOKStrategy(), start2, dest2, total_floors)

    print("--- Comparison ---")
    print(f"  FCFS: {r2['FCFS']} floors")
    print(f"  SCAN: {r2['SCAN']} floors")
    print(f"  LOOK: {r2['LOOK']} floors")
    print(f"  SCAN wasted {r2['SCAN'] - r2['LOOK']} floors sweeping to extremes")


if __name__ == "__main__":
    demo()
