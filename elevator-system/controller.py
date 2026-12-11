"""Phase 3: Multi-elevator dispatch — simple scoring + path-aware scoring."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dataclasses import dataclass, field
from typing import Protocol, Optional
from models import Direction, ElevatorState, Elevator


@dataclass
class FloorRequest:
    """External hall call: someone on a floor pressed UP or DOWN."""
    floor: int
    direction: Direction
    created_tick: int = 0


# -- Dispatch Strategy Protocol ---------------------------------------

class DispatchStrategy(Protocol):
    """Which elevator answers a hall call? Strategy pattern."""

    def assign(
        self,
        request: FloorRequest,
        elevators: list[Elevator],
        current_tick: int,
    ) -> Optional[Elevator]:
        """Return best elevator for this request, or None."""
        ...


# -- Strategy 1: Simple Scoring ---------------------------------------

class SimpleDispatch:
    """Score = base_distance - age_urgency. Lowest score wins.

    Base distance:
      Same direction, ahead:     abs(elevator.floor - request.floor)
      IDLE:                      abs(elevator.floor - request.floor) + 1
      Opposite / already passed: abs(elevator.floor - request.floor) + 2 * total_floors

    Anti-starvation:
      age = current_tick - request.created_tick
      urgency = max(0, (age - threshold) * weight)
      final_score = base - urgency
    """

    def __init__(self, starvation_threshold: int = 20, urgency_weight: int = 10):
        self.starvation_threshold = starvation_threshold
        self.urgency_weight = urgency_weight

    def _base_score(self, elevator: Elevator, request: FloorRequest) -> float:
        distance = abs(elevator.current_floor - request.floor)

        # Can't dispatch to MAINTENANCE or EMERGENCY
        if elevator.state in (ElevatorState.MAINTENANCE, ElevatorState.EMERGENCY):
            return float("inf")

        # IDLE -- small penalty for startup cost
        if elevator.state == ElevatorState.IDLE:
            return distance + 1

        # Moving -- check direction alignment
        elevator_dir = (Direction.UP if elevator.state == ElevatorState.MOVING_UP
                        else Direction.DOWN)
        same_direction = elevator_dir == request.direction

        if same_direction:
            # Is the request ahead of the elevator in its current direction?
            if elevator_dir == Direction.UP and request.floor >= elevator.current_floor:
                return distance  # will pass by naturally
            if elevator_dir == Direction.DOWN and request.floor <= elevator.current_floor:
                return distance  # will pass by naturally
            # Same direction but already passed -- must complete sweep + come back
            return distance + 2 * elevator.total_floors

        # Opposite direction -- must reverse first
        return distance + 2 * elevator.total_floors

    def _urgency(self, request: FloorRequest, current_tick: int) -> float:
        age = current_tick - request.created_tick
        return max(0, (age - self.starvation_threshold) * self.urgency_weight)

    def assign(
        self,
        request: FloorRequest,
        elevators: list[Elevator],
        current_tick: int,
    ) -> Optional[Elevator]:
        best = None
        best_score = float("inf")

        for e in elevators:
            score = self._base_score(e, request) - self._urgency(request, current_tick)
            if score < best_score:
                best_score = score
                best = e

        return best


# -- Strategy 2: Path-Aware Scoring -----------------------------------

class PathAwareDispatch:
    """Score based on EXTRA travel adding this request would cost.

    Instead of raw distance, calculates:
      current_travel = total travel to serve existing destinations
      new_travel     = total travel if we add this request's floor
      extra_cost     = new_travel - current_travel

    Elevator where the request fits most naturally wins.
    """

    def __init__(self, starvation_threshold: int = 20, urgency_weight: int = 10):
        self.starvation_threshold = starvation_threshold
        self.urgency_weight = urgency_weight

    def _sweep_cost(self, current_floor: int, direction: Direction,
                    destinations: set[int]) -> int:
        """Calculate total travel for a LOOK sweep through destinations."""
        if not destinations:
            return 0

        up_dests = sorted(d for d in destinations if d >= current_floor)
        down_dests = sorted((d for d in destinations if d < current_floor), reverse=True)

        cost = 0
        pos = current_floor

        if direction == Direction.UP:
            # Sweep up first, then down
            if up_dests:
                cost += up_dests[-1] - pos  # travel to farthest up
                pos = up_dests[-1]
            if down_dests:
                cost += pos - down_dests[-1]  # travel to farthest down
        else:
            # Sweep down first, then up
            if down_dests:
                cost += pos - down_dests[-1]
                pos = down_dests[-1]
            if up_dests:
                cost += up_dests[-1] - pos

        return cost

    def _base_score(self, elevator: Elevator, request: FloorRequest) -> float:
        if elevator.state in (ElevatorState.MAINTENANCE, ElevatorState.EMERGENCY):
            return float("inf")

        direction = (Direction.UP if elevator.state in (ElevatorState.IDLE, ElevatorState.MOVING_UP)
                     else Direction.DOWN)

        # Cost without the new request
        current_cost = self._sweep_cost(
            elevator.current_floor, direction, elevator.destinations
        )

        # Cost with the new request added
        new_dests = elevator.destinations | {request.floor}
        new_cost = self._sweep_cost(
            elevator.current_floor, direction, new_dests
        )

        extra = new_cost - current_cost

        # Direction mismatch penalty: will the elevator be going the
        # right direction when it reaches the request floor?
        # If going DOWN and request.floor < current, elevator arrives going DOWN.
        # If going UP and request.floor > current, elevator arrives going UP.
        # After a reversal, the direction flips.
        if direction == Direction.UP:
            # Floors above current: arrived at going UP
            # Floors below current: arrived at going DOWN (after reversal)
            arrival_dir = Direction.UP if request.floor >= elevator.current_floor else Direction.DOWN
        else:
            arrival_dir = Direction.DOWN if request.floor <= elevator.current_floor else Direction.UP

        if arrival_dir != request.direction:
            extra += 2 * elevator.total_floors  # wrong direction penalty

        # Small penalty for IDLE startup
        if elevator.state == ElevatorState.IDLE:
            extra += 1

        return extra

    def _urgency(self, request: FloorRequest, current_tick: int) -> float:
        age = current_tick - request.created_tick
        return max(0, (age - self.starvation_threshold) * self.urgency_weight)

    def assign(
        self,
        request: FloorRequest,
        elevators: list[Elevator],
        current_tick: int,
    ) -> Optional[Elevator]:
        best = None
        best_score = float("inf")

        for e in elevators:
            score = self._base_score(e, request) - self._urgency(request, current_tick)
            if score < best_score:
                best_score = score
                best = e

        return best


# -- Controller -------------------------------------------------------

class ElevatorController:
    """Public API. Owns elevators, delegates dispatch to strategy."""

    def __init__(self, num_elevators: int, total_floors: int,
                 dispatch: DispatchStrategy):
        self.total_floors = total_floors
        self.elevators = [
            Elevator(i, total_floors) for i in range(num_elevators)
        ]
        self.dispatch = dispatch
        self.tick = 0
        self.pending_requests: list[FloorRequest] = []

    def request_floor(self, floor: int, direction: Direction) -> Optional[Elevator]:
        """Hall call -- external request. Dispatches to best elevator."""
        req = FloorRequest(floor=floor, direction=direction, created_tick=self.tick)
        chosen = self.dispatch.assign(req, self.elevators, self.tick)
        if chosen:
            chosen.add_destination(floor)
            self.pending_requests.append(req)
        return chosen

    def select_floor(self, elevator_id: int, floor: int) -> None:
        """Cabin call -- passenger inside presses a floor button."""
        self.elevators[elevator_id].add_destination(floor)

    def move_step(self) -> None:
        """Advance all elevators by one tick."""
        for e in self.elevators:
            e.move_step()
        self.tick += 1

    def status(self) -> str:
        lines = [f"Tick {self.tick}:"]
        for e in self.elevators:
            lines.append(f"  {e}")
        return "\n".join(lines)


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 3: Multi-Elevator Dispatch ===\n")

    total_floors = 15

    # Scenario from Q11
    print("--- Scenario: Which elevator answers floor 8 UP? ---\n")

    for name, strategy in [("Simple", SimpleDispatch()),
                           ("PathAware", PathAwareDispatch())]:
        print(f"  [{name} Dispatch]")

        ctrl = ElevatorController(3, total_floors, strategy)
        # Set up elevator positions and states
        eA, eB, eC = ctrl.elevators

        # Elevator A: floor 4, MOVING_UP, dest={7, 11}
        eA.current_floor = 4
        eA.add_destination(7)
        eA.add_destination(11)
        eA.move_step()  # starts MOVING_UP, now at floor 5

        # Elevator B: floor 9, MOVING_DOWN, dest={5, 2}
        eB.current_floor = 10
        eB.add_destination(5)
        eB.add_destination(2)
        eB.move_step()  # starts MOVING_DOWN, now at floor 9

        # Elevator C: floor 6, IDLE
        eC.current_floor = 6

        print(f"    A: floor={eA.current_floor}, {eA.state.value}, dest={sorted(eA.destinations)}")
        print(f"    B: floor={eB.current_floor}, {eB.state.value}, dest={sorted(eB.destinations)}")
        print(f"    C: floor={eC.current_floor}, {eC.state.value}, dest={sorted(eC.destinations)}")

        # Dispatch: floor 8, UP
        chosen = ctrl.request_floor(8, Direction.UP)
        print(f"    -> Floor 8 UP assigned to: Elevator {chosen.id if chosen else 'NONE'}")

        # Show scores for transparency
        req = FloorRequest(floor=8, direction=Direction.UP, created_tick=0)
        for e in [eA, eB, eC]:
            score = strategy._base_score(e, req)
            label = chr(ord('A') + e.id)
            print(f"       Elevator {label} score: {score}")
        print()

    # Scenario 2: Anti-starvation demo
    print("\n--- Scenario 2: Anti-starvation ---\n")

    strategy = SimpleDispatch(starvation_threshold=5, urgency_weight=10)
    ctrl = ElevatorController(2, total_floors, strategy)
    eA, eB = ctrl.elevators

    # Elevator A: floor 2, MOVING_UP
    eA.current_floor = 2
    eA.add_destination(6)
    eA.move_step()  # MOVING_UP, floor 3

    # Elevator B: floor 13, MOVING_DOWN
    eB.current_floor = 13
    eB.add_destination(10)
    eB.move_step()  # MOVING_DOWN, floor 12

    # Old request at floor 14, UP -- been waiting 10 ticks
    old_req = FloorRequest(floor=14, direction=Direction.UP, created_tick=0)
    ctrl.tick = 10  # simulate time passing

    print(f"  A: floor={eA.current_floor}, {eA.state.value}")
    print(f"  B: floor={eB.current_floor}, {eB.state.value}")
    print(f"  Request: floor 14 UP, waiting since tick 0 (age=10, threshold=5)")
    print()

    for e in [eA, eB]:
        base = strategy._base_score(e, old_req)
        urgency = strategy._urgency(old_req, ctrl.tick)
        final = base - urgency
        label = chr(ord('A') + e.id)
        print(f"  Elevator {label}: base={base}, urgency={urgency}, final={final}")

    chosen = strategy.assign(old_req, ctrl.elevators, ctrl.tick)
    print(f"\n  Winner: Elevator {chr(ord('A') + chosen.id)}")
    print(f"  (urgency override made the stale request win dispatch)")


if __name__ == "__main__":
    demo()
