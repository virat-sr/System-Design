"""Game rules: move validation, check, checkmate, stalemate.

Design Patterns:
  - State Machine:   GameState tracks IN_PROGRESS → WIN/DRAW.
  - Memento:         Board.clone() for legality simulation.
  - Two-layer validation:
      Layer 1: piece.get_pseudo_legal_moves() — pure geometry
      Layer 2: Game.make_move() — simulate on clone, reject if own king in check

  This separation prevents infinite recursion:
    is_in_check() → get_attack_squares() (geometry only, never calls is_in_check)
"""

from __future__ import annotations

from models import Color, GameState, Position
from board import Board
from pieces import Pawn, King


class Game:
    """Orchestrates a chess game: turns, move validation, win/draw detection."""

    def __init__(self, board: Board | None = None) -> None:
        self.board = board or Board.standard_setup()
        self.current_color = Color.WHITE
        self.state = GameState.IN_PROGRESS
        self.move_history: list[str] = []

    def make_move(self, from_pos: Position, to_pos: Position) -> bool:
        """Attempt a move. Returns True if successful.

        Validation steps:
          1. Game must be in progress
          2. Source piece must exist and belong to current player
          3. Destination must be in piece's pseudo-legal moves (geometry)
          4. Simulate on cloned board — reject if own king left in check
          5. Apply to real board
          6. Check opponent: checkmate, stalemate, or continue
        """
        # Step 1: Game in progress?
        if self.state != GameState.IN_PROGRESS:
            print(f"  ❌ Game is over: {self.state}")
            return False

        # Step 2: Valid source piece?
        piece = self.board.get_piece(from_pos)
        if piece is None:
            print(f"  ❌ No piece at {from_pos}")
            return False
        if piece.color != self.current_color:
            print(f"  ❌ {from_pos} has {piece.color}'s {piece.__class__.__name__}, but it's {self.current_color}'s turn")
            return False

        # Step 3: Destination in pseudo-legal moves?
        legal_destinations = piece.get_pseudo_legal_moves(self.board)
        if to_pos not in legal_destinations:
            print(f"  ❌ {piece.__class__.__name__} at {from_pos} can't move to {to_pos}")
            return False

        # Step 4: Simulate on clone — does this leave own king in check?
        sim = self.board.clone()
        sim.move_piece(from_pos, to_pos)
        if sim.is_in_check(self.current_color):
            print(f"  ❌ Illegal: moving {piece.__class__.__name__} to {to_pos} leaves your King in check")
            return False

        # Step 5: Apply to real board
        captured = self.board.move_piece(from_pos, to_pos)

        # Record move
        capture_str = f"x{captured.__class__.__name__}" if captured else ""
        move_str = f"{piece.__class__.__name__} {from_pos}→{to_pos}{capture_str}"
        self.move_history.append(move_str)
        print(f"  ✅ {self.current_color}: {move_str}")

        # Pawn promotion (auto-promote to Queen for simplicity)
        # ponytail: auto-Queen, add choice when player requests
        if isinstance(piece, Pawn):
            promo_row = 0 if piece.color == Color.WHITE else 7
            if to_pos.row == promo_row:
                from pieces import Queen
                queen = Queen(piece.color, to_pos)
                queen.has_moved = True
                self.board.set_piece(to_pos, queen)
                print(f"  👑 Pawn promoted to Queen!")

        # Step 6: Check opponent status
        opponent = self.current_color.opponent()
        in_check = self.board.is_in_check(opponent)
        has_moves = self._has_legal_moves(opponent)

        if not has_moves:
            if in_check:
                # Checkmate!
                self.state = (
                    GameState.WHITE_WINS if self.current_color == Color.WHITE
                    else GameState.BLACK_WINS
                )
                print(f"  ♚ CHECKMATE! {self.current_color} wins!")
            else:
                # Stalemate — draw
                self.state = GameState.DRAW
                print(f"  🤝 STALEMATE! {opponent} has no legal moves. Draw.")
        elif in_check:
            print(f"  ♚ {opponent} is in CHECK!")

        # Switch turn
        self.current_color = opponent
        return True

    def _has_legal_moves(self, color: Color) -> bool:
        """Check if a player has any legal move.

        For each piece, test each pseudo-legal move on a cloned board.
        A move is legal if it doesn't leave own king in check.
        Returns True as soon as one legal move is found (early exit).
        """
        for piece in self.board.get_pieces(color):
            for target in piece.get_pseudo_legal_moves(self.board):
                sim = self.board.clone()
                sim.move_piece(piece.position, target)
                if not sim.is_in_check(color):
                    return True  # at least one legal move exists
        return False

    def get_legal_moves(self, pos: Position) -> list[Position]:
        """Get all legal moves for a piece at the given position.
        Useful for the interactive demo — highlight where a piece can go.
        """
        piece = self.board.get_piece(pos)
        if piece is None or piece.color != self.current_color:
            return []
        legal = []
        for target in piece.get_pseudo_legal_moves(self.board):
            sim = self.board.clone()
            sim.move_piece(pos, target)
            if not sim.is_in_check(self.current_color):
                legal.append(target)
        return legal
