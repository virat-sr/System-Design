"""Phase 1: Core models — enums, state machine, Elevator."""

from enum import Enum


class Direction(Enum):
    UP = "UP"
    DOWN = "DOWN"


class ElevatorState(Enum):
    IDLE = "IDLE"
    MOVING_UP = "MOVING_UP"
    MOVING_DOWN = "MOVING_DOWN"
    MAINTENANCE = "MAINTENANCE"
    EMERGENCY = "EMERGENCY"


# Valid state transitions — the state machine
VALID_TRANSITIONS: dict[ElevatorState, set[ElevatorState]] = {
    ElevatorState.IDLE: {
        ElevatorState.MOVING_UP,
        ElevatorState.MOVING_DOWN,
        ElevatorState.MAINTENANCE,
        ElevatorState.EMERGENCY,
    },
    ElevatorState.MOVING_UP: {
        ElevatorState.IDLE,       # no more UP destinations
        ElevatorState.EMERGENCY,  # fire alarm
    },
    ElevatorState.MOVING_DOWN: {
        ElevatorState.IDLE,       # no more DOWN destinations
        ElevatorState.EMERGENCY,  # fire alarm
    },
    ElevatorState.MAINTENANCE: {
        ElevatorState.IDLE,       # service complete
        ElevatorState.EMERGENCY,  # fire during maintenance
    },
    ElevatorState.EMERGENCY: {
        ElevatorState.IDLE,       # all-clear, at safe floor
    },
}


class Elevator:
    """Single elevator car with state machine and sorted destinations."""

    def __init__(self, elevator_id: int, total_floors: int, start_floor: int = 0):
        self.id = elevator_id
        self.total_floors = total_floors
        self.current_floor = start_floor
        self.state = ElevatorState.IDLE
        self.direction = Direction.UP  # default, only matters when moving
        self.destinations: set[int] = set()

    def _transition(self, new_state: ElevatorState) -> None:
        """Transition to new state. Raises if transition is invalid."""
        if new_state not in VALID_TRANSITIONS[self.state]:
            raise ValueError(
                f"Invalid transition: {self.state.value} -> {new_state.value}"
            )
        self.state = new_state

    def add_destination(self, floor: int) -> None:
        """Add a floor to visit. Rejects if in EMERGENCY or MAINTENANCE."""
        if self.state in (ElevatorState.EMERGENCY, ElevatorState.MAINTENANCE):
            print(f"  [WARN] Elevator {self.id} in {self.state.value} -- rejecting floor {floor}")
            return
        if not 0 <= floor < self.total_floors:
            raise ValueError(f"Floor {floor} out of range [0, {self.total_floors - 1}]")
        self.destinations.add(floor)

    def move_step(self) -> None:
        """Advance one floor in current direction. Core simulation tick."""
        if self.state == ElevatorState.IDLE:
            # Decide direction from destinations
            if not self.destinations:
                return
            # Pick direction based on nearest destination
            nearest = min(self.destinations, key=lambda f: abs(f - self.current_floor))
            if nearest > self.current_floor:
                self._transition(ElevatorState.MOVING_UP)
                self.direction = Direction.UP
            elif nearest < self.current_floor:
                self._transition(ElevatorState.MOVING_DOWN)
                self.direction = Direction.DOWN
            else:
                # Already at destination
                self.destinations.discard(self.current_floor)
                return

        if self.state == ElevatorState.MOVING_UP:
            self.current_floor += 1
        elif self.state == ElevatorState.MOVING_DOWN:
            self.current_floor -= 1
        else:
            return  # MAINTENANCE/EMERGENCY — don't move

        # Arrived at a destination? Stop here.
        if self.current_floor in self.destinations:
            self.destinations.discard(self.current_floor)
            print(f"  [STOP] Elevator {self.id} stopped at floor {self.current_floor}")

        # No more destinations in current direction? Go IDLE (LOOK reversal point)
        if self.state == ElevatorState.MOVING_UP:
            if not any(d > self.current_floor for d in self.destinations):
                self._transition(ElevatorState.IDLE)
        elif self.state == ElevatorState.MOVING_DOWN:
            if not any(d < self.current_floor for d in self.destinations):
                self._transition(ElevatorState.IDLE)

    def trigger_emergency(self, safe_floor: int = 0) -> None:
        """Emergency mode — clear destinations, head to safe floor."""
        self._transition(ElevatorState.EMERGENCY)
        self.destinations.clear()
        print(f"  [EMERGENCY] Elevator {self.id} -- heading to floor {safe_floor}")
        # In a real sim, we'd route to safe_floor. For now, mark state.

    def snapshot(self) -> dict:
        """Thread-safe read of current state (used by dispatch later)."""
        return {
            "id": self.id,
            "floor": self.current_floor,
            "state": self.state,
            "direction": self.direction,
            "destinations": set(self.destinations),
        }

    def __repr__(self) -> str:
        dest = sorted(self.destinations) if self.destinations else "none"
        return (
            f"Elevator {self.id}: floor={self.current_floor}, "
            f"state={self.state.value}, dir={self.direction.value}, "
            f"dest={dest}"
        )


# ── Self-check ──────────────────────────────────────────────
def demo():
    print("=== Phase 1: Elevator Model Demo ===\n")

    e = Elevator(elevator_id=1, total_floors=10, start_floor=5)
    print(f"Start: {e}\n")

    # Add destinations
    e.add_destination(8)
    e.add_destination(2)
    try:
        e.add_destination(10)  # out of range — 10 floors = 0-9
    except ValueError as ex:
        print(f"  Floor 10 rejected: {ex}")
    print(f"After adding 8, 2: {e}\n")

    # Simulate ticks — should go UP first (8 is closer going UP from 5)
    # Actually nearest is 2 (distance 3) vs 8 (distance 3) — tie, let's see
    print("--- Simulation ticks ---")
    for tick in range(15):
        e.move_step()
        print(f"  tick {tick:2d}: {e}")
        if e.state == ElevatorState.IDLE and not e.destinations:
            print("  [DONE] All destinations served!")
            break

    # State machine validation
    print("\n--- State machine tests ---")
    e2 = Elevator(elevator_id=2, total_floors=10)
    try:
        e2._transition(ElevatorState.MOVING_UP)
        print("  IDLE -> MOVING_UP: OK")
    except ValueError as ex:
        print(f"  IDLE -> MOVING_UP: FAIL {ex}")

    try:
        e2._transition(ElevatorState.MOVING_DOWN)  # MOVING_UP -> MOVING_DOWN
        print("  MOVING_UP -> MOVING_DOWN: OK (should not happen!)")
    except ValueError as ex:
        print(f"  MOVING_UP -> MOVING_DOWN: BLOCKED correctly -- {ex}")

    # Emergency from any state
    e3 = Elevator(elevator_id=3, total_floors=10, start_floor=7)
    e3.add_destination(9)
    e3.move_step()  # starts moving up
    print(f"\n  Elevator 3 state: {e3.state.value}")
    e3.trigger_emergency()
    print(f"  After emergency: {e3.state.value}, destinations: {e3.destinations}")

    # Reject destination during emergency
    e3.add_destination(5)


if __name__ == "__main__":
    demo()
