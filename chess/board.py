"""Board representation and check detection.

Design Patterns:
  - Sparse Map:    Dict[Position, Piece] — max 32 entries, cheap to clone.
  - Factory:       standard_setup() builds the initial 32-piece layout.
  - Memento/Clone: clone() creates a snapshot for legality simulation.
                   We simulate moves on a clone to avoid mutating real state.
"""

from __future__ import annotations

from models import Color, Position
from pieces import Bishop, King, Knight, Pawn, Piece, Queen, Rook


class Board:
    """Sparse board representation. Only occupied squares are stored."""

    def __init__(self) -> None:
        self._grid: dict[Position, Piece] = {}

    def get_piece(self, pos: Position) -> Piece | None:
        return self._grid.get(pos)

    def set_piece(self, pos: Position, piece: Piece) -> None:
        piece.position = pos
        self._grid[pos] = piece

    def remove_piece(self, pos: Position) -> Piece | None:
        return self._grid.pop(pos, None)

    def move_piece(self, from_pos: Position, to_pos: Position) -> Piece | None:
        """Move a piece, returning any captured piece. Sets has_moved flag."""
        piece = self._grid.pop(from_pos, None)
        if piece is None:
            return None
        captured = self._grid.pop(to_pos, None)
        piece.position = to_pos
        piece.has_moved = True
        self._grid[to_pos] = piece
        return captured

    def get_pieces(self, color: Color) -> list[Piece]:
        return [p for p in self._grid.values() if p.color == color]

    def find_king(self, color: Color) -> Position | None:
        for p in self._grid.values():
            if isinstance(p, King) and p.color == color:
                return p.position
        return None

    def is_in_check(self, color: Color) -> bool:
        """Is the king of this color under attack?

        Uses get_attack_squares() (pure geometry, no recursion).
        Iterates opponent's pieces, checks if any attack the king's square.
        """
        king_pos = self.find_king(color)
        if king_pos is None:
            return False
        opponent = color.opponent()
        for piece in self.get_pieces(opponent):
            if king_pos in piece.get_attack_squares(self):
                return True
        return False

    def clone(self) -> Board:
        """Pattern: Memento — shallow copy of grid with cloned pieces.
        Used for legality simulation: test a move without mutating real board.
        Max 32 piece clones → O(1) in chess terms.
        """
        new_board = Board()
        for pos, piece in self._grid.items():
            cloned = piece.clone()
            cloned.position = pos
            new_board._grid[pos] = cloned
        return new_board

    def print_board(self) -> None:
        """ASCII board display with coordinates."""
        print()
        print("    a   b   c   d   e   f   g   h")
        print("  ┌───┬───┬───┬───┬───┬───┬───┬───┐")
        for row in range(8):
            rank = 8 - row
            pieces_str = []
            for col in range(8):
                piece = self.get_piece(Position(row, col))
                if piece:
                    pieces_str.append(f" {piece.symbol} ")
                else:
                    # Checkerboard pattern for empty squares
                    pieces_str.append(" · " if (row + col) % 2 == 0 else "   ")
            print(f"{rank} │{'│'.join(pieces_str)}│ {rank}")
            if row < 7:
                print("  ├───┼───┼───┼───┼───┼───┼───┼───┤")
        print("  └───┴───┴───┴───┴───┴───┴───┴───┘")
        print("    a   b   c   d   e   f   g   h")
        print()

    @staticmethod
    def standard_setup() -> Board:
        """Pattern: Factory — creates the standard 32-piece starting position."""
        board = Board()

        # Back rank piece order
        back_rank = [Rook, Knight, Bishop, Queen, King, Bishop, Knight, Rook]

        # Black pieces (rows 0-1)
        for col, piece_cls in enumerate(back_rank):
            board.set_piece(Position(0, col), piece_cls(Color.BLACK, Position(0, col)))
        for col in range(8):
            board.set_piece(Position(1, col), Pawn(Color.BLACK, Position(1, col)))

        # White pieces (rows 6-7)
        for col in range(8):
            board.set_piece(Position(6, col), Pawn(Color.WHITE, Position(6, col)))
        for col, piece_cls in enumerate(back_rank):
            board.set_piece(Position(7, col), piece_cls(Color.WHITE, Position(7, col)))

        return board
