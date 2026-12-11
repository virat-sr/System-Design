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
