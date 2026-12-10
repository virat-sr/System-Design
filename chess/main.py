"""Interactive Chess — play in the terminal.

Run: python main.py
     uv run python -X utf8 main.py  (Windows)

Commands:
  e2 e4       — move piece from e2 to e4
  moves e2    — show legal moves for piece at e2
  board       — reprint the board
  history     — show move history
  undo        — (not implemented, extension point)
  resign      — current player resigns
  quit        — exit
"""

from models import Color, GameState, Position
from game import Game


def parse_position(s: str) -> Position | None:
    """Parse algebraic notation like 'e2' to Position(6, 4)."""
    s = s.strip().lower()
    if len(s) != 2:
        return None
    col = ord(s[0]) - ord("a")
    row = 8 - int(s[1]) if s[1].isdigit() else -1
    pos = Position(row, col)
    return pos if pos.is_valid() else None


def main() -> None:
    game = Game()

    print("♟  Chess — Interactive Demo")
    print("=" * 40)
    print("Enter moves as: e2 e4")
    print("Type 'help' for commands")
    print()

    while game.state == GameState.IN_PROGRESS:
        game.board.print_board()

        color_sym = "⬜" if game.current_color == Color.WHITE else "⬛"
        prompt = f"{color_sym} {game.current_color}'s turn > "

        try:
            user_input = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print("\n👋 Bye!")
            return

        if not user_input:
            continue

        parts = user_input.lower().split()
        cmd = parts[0]

        if cmd in ("quit", "exit", "q"):
            print("👋 Bye!")
            return

        elif cmd == "help":
            print("  e2 e4     — move piece from e2 to e4")
            print("  moves e2  — show legal moves for piece at e2")
            print("  board     — reprint the board")
            print("  history   — show move history")
            print("  resign    — current player resigns")
            print("  quit      — exit")

        elif cmd == "board":
            pass  # board reprints at top of loop

        elif cmd == "history":
            if not game.move_history:
                print("  No moves yet.")
            else:
                for i, move in enumerate(game.move_history, 1):
                    print(f"  {i}. {move}")

        elif cmd == "resign":
            winner = game.current_color.opponent()
            game.state = (
                GameState.WHITE_WINS if winner == Color.WHITE
                else GameState.BLACK_WINS
            )
            print(f"  🏳️  {game.current_color} resigns. {winner} wins!")

        elif cmd == "moves":
            if len(parts) < 2:
                print("  Usage: moves e2")
                continue
            pos = parse_position(parts[1])
            if pos is None:
                print(f"  ❌ Invalid position: {parts[1]}")
                continue
            legal = game.get_legal_moves(pos)
            piece = game.board.get_piece(pos)
            if not piece:
                print(f"  No piece at {pos}")
            elif not legal:
                print(f"  {piece.__class__.__name__} at {pos}: no legal moves")
            else:
                move_strs = ", ".join(str(m) for m in legal)
                print(f"  {piece.__class__.__name__} at {pos} can move to: {move_strs}")

        else:
            # Assume it's a move: "e2 e4" or "e2e4"
            if len(parts) == 2:
                from_pos = parse_position(parts[0])
                to_pos = parse_position(parts[1])
            elif len(parts) == 1 and len(cmd) == 4:
                from_pos = parse_position(cmd[:2])
                to_pos = parse_position(cmd[2:])
            else:
                print(f"  ❌ Unknown command: {user_input}. Type 'help'.")
                continue

            if from_pos is None or to_pos is None:
                print(f"  ❌ Invalid positions. Use algebraic notation: e2 e4")
                continue

            game.make_move(from_pos, to_pos)

    # Game over
    game.board.print_board()
    print(f"🏁 Game Over: {game.state.name}")
    print(f"   Total moves: {len(game.move_history)}")


if __name__ == "__main__":
    main()
