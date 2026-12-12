"""Phase 6: Interactive elevator simulation with ASCII visualization.

Run: uv run python main.py
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from models import Direction, ElevatorState, Elevator
from controller import ElevatorController, SimpleDispatch, PathAwareDispatch


def draw(elevators: list[Elevator], total_floors: int, tick: int):
    """ASCII visualization of all elevators."""
    print(f"\n  Tick {tick}")
    print(f"  {'':>8}", end="")
    for e in elevators:
        print(f"  E{e.id:<3}", end="")
    print()

    for floor in range(total_floors - 1, -1, -1):
        label = f"  F{floor:>2}  |"
        print(label, end="")
        for e in elevators:
            if e.current_floor == floor:
                # Show elevator car with state
                if e.state == ElevatorState.MOVING_UP:
                    sym = " [^] "
                elif e.state == ElevatorState.MOVING_DOWN:
                    sym = " [v] "
                elif e.state == ElevatorState.IDLE:
                    sym = " [-] "
                elif e.state == ElevatorState.EMERGENCY:
                    sym = " [!] "
                else:
                    sym = " [M] "
            elif floor in e.destinations:
                sym = "  *  "  # pending destination
            else:
                sym = "  .  "
            print(sym, end="")
        print("|")

    # Footer with elevator info
    print(f"  {'':>8}", end="")
    for _ in elevators:
        print("------", end="")
    print()
    for e in elevators:
        dests = sorted(e.destinations) if e.destinations else "none"
        print(f"  E{e.id}: floor={e.current_floor} {e.state.value} dest={dests}")


def print_help():
    print("""
  Commands:
    h <floor> <u|d>  -- Hall call: request elevator at floor, going up/down
    c <eid> <floor>  -- Cabin call: passenger in elevator <eid> presses floor
    s                -- Step: advance all elevators by 1 tick
    s <n>            -- Step N ticks
    r                -- Run until all elevators are idle
    swap             -- Swap dispatch strategy (Simple <-> PathAware)
    zone             -- Toggle zoning mode
    emergency        -- Trigger emergency on all elevators
    clear            -- Clear emergency, return to idle
    q                -- Quit
    ?                -- Show this help
""")


def main():
    total_floors = 15
    num_elevators = 3
    strategy = SimpleDispatch()
    strategy_name = "Simple"

    ctrl = ElevatorController(num_elevators, total_floors, strategy)

    # Spread elevators across building
    ctrl.elevators[0].current_floor = 0
    ctrl.elevators[1].current_floor = 7
    ctrl.elevators[2].current_floor = 14

    print("=== Elevator System Simulator ===")
    print(f"  {num_elevators} elevators, {total_floors} floors (0-{total_floors-1})")
    print(f"  Dispatch: {strategy_name}")
    print_help()
    draw(ctrl.elevators, total_floors, ctrl.tick)

    while True:
        try:
            raw = input("\n  > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n  Bye!")
            break

        if not raw:
            continue

        parts = raw.split()
        cmd = parts[0]

        if cmd == "q":
            print("  Bye!")
            break

        elif cmd == "?":
            print_help()

        elif cmd == "h":
            # Hall call
            if len(parts) != 3:
                print("  Usage: h <floor> <u|d>")
                continue
            try:
                floor = int(parts[1])
                d = Direction.UP if parts[2] == "u" else Direction.DOWN
            except (ValueError, IndexError):
                print("  Usage: h <floor> <u|d>")
                continue
            if not 0 <= floor < total_floors:
                print(f"  Floor must be 0-{total_floors-1}")
                continue
            chosen = ctrl.request_floor(floor, d)
            if chosen:
                print(f"  -> Dispatched to Elevator {chosen.id}")
            else:
                print("  -> No elevator available")
            draw(ctrl.elevators, total_floors, ctrl.tick)

        elif cmd == "c":
            # Cabin call
            if len(parts) != 3:
                print("  Usage: c <elevator_id> <floor>")
                continue
            try:
                eid = int(parts[1])
                floor = int(parts[2])
            except ValueError:
                print("  Usage: c <elevator_id> <floor>")
                continue
            if not 0 <= eid < num_elevators:
                print(f"  Elevator ID must be 0-{num_elevators-1}")
                continue
            if not 0 <= floor < total_floors:
                print(f"  Floor must be 0-{total_floors-1}")
                continue
            ctrl.select_floor(eid, floor)
            print(f"  -> Elevator {eid} now heading to floor {floor}")
            draw(ctrl.elevators, total_floors, ctrl.tick)

        elif cmd == "s":
            # Step
            n = 1
            if len(parts) > 1:
                try:
                    n = int(parts[1])
                except ValueError:
                    n = 1
            for _ in range(n):
                ctrl.move_step()
            draw(ctrl.elevators, total_floors, ctrl.tick)

        elif cmd == "r":
            # Run until idle
            max_ticks = 100
            ran = 0
            while ran < max_ticks:
                all_idle = all(
                    e.state == ElevatorState.IDLE and not e.destinations
                    for e in ctrl.elevators
                )
                if all_idle:
                    break
                ctrl.move_step()
                ran += 1
            print(f"  Ran {ran} ticks")
            draw(ctrl.elevators, total_floors, ctrl.tick)

        elif cmd == "swap":
            if strategy_name == "Simple":
                strategy = PathAwareDispatch()
                strategy_name = "PathAware"
            else:
                strategy = SimpleDispatch()
                strategy_name = "Simple"
            ctrl.dispatch = strategy
            print(f"  Switched to {strategy_name} dispatch")

        elif cmd == "emergency":
            for e in ctrl.elevators:
                e.trigger_emergency(safe_floor=0)
            # Move all to floor 0
            for _ in range(total_floors):
                ctrl.move_step()
            print("  EMERGENCY: All elevators heading to floor 0")
            draw(ctrl.elevators, total_floors, ctrl.tick)

        elif cmd == "clear":
            for e in ctrl.elevators:
                if e.state == ElevatorState.EMERGENCY:
                    e.state = ElevatorState.IDLE
            print("  Emergency cleared")
            draw(ctrl.elevators, total_floors, ctrl.tick)

        else:
            print(f"  Unknown command: {cmd}. Type ? for help.")


if __name__ == "__main__":
    main()
