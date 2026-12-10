"""Piece hierarchy for Chess LLD.

Design Patterns:
  - Polymorphism:     6 subclasses of Piece, each overrides movement geometry.
  - Template Method:  _sliding_moves() shared by Rook, Bishop, Queen.
  - Open/Closed:      Add a new piece type = add a new subclass. No existing code changes.
  - Liskov:           All Piece subclasses are interchangeable via the ABC interface.

Key Design Decision — Two separate methods per piece:
  - get_attack_squares(): Pure geometry. Where can this piece ATTACK?
    Used by is_in_check(). Never calls legality checks → no recursion.
  - get_pseudo_legal_moves(): Where can this piece MOVE? (before self-check filter)
    For most pieces, same as attack squares. For Pawn, different.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from copy import copy
from typing import TYPE_CHECKING

from models import Color, Position

if TYPE_CHECKING:
    from board import Board


class Piece(ABC):
    """Abstract base for all chess pieces.

    Pattern: Abstract Base Class — defines the interface all pieces must implement.
    Subclasses override get_attack_squares() and optionally get_pseudo_legal_moves().
    """

    def __init__(self, color: Color, position: Position) -> None:
        self.color = color
        self.position = position
        self.has_moved = False

    @abstractmethod
    def get_attack_squares(self, board: Board) -> list[Position]:
        """Return squares this piece can ATTACK (pure geometry, no legality check).
        Used by is_in_check(). Must never call is_in_check → prevents recursion.
        """

    def get_pseudo_legal_moves(self, board: Board) -> list[Position]:
        """Return candidate moves before self-check filter.
        Default: same as attack squares. Pawn overrides this.
        """
        return self.get_attack_squares(board)

    def clone(self) -> Piece:
        """Pattern: Prototype — polymorphic copy for board cloning."""
        cloned = copy(self)
        return cloned

    @property
    @abstractmethod
    def symbol(self) -> str:
        """Single character for board display (uppercase=White, lowercase=Black)."""

    def __str__(self) -> str:
        return f"{self.symbol} at {self.position}"

    def _sliding_moves(self, board: Board, directions: list[tuple[int, int]]) -> list[Position]:
        """Pattern: Template Method — shared ray traversal for Rook, Bishop, Queen.

        Walks in each direction until hitting the board edge or a piece.
        Captures enemy pieces, blocks on own pieces.
        """
        moves = []
        for dr, dc in directions:
            r, c = self.position.row + dr, self.position.col + dc
            while 0 <= r < 8 and 0 <= c < 8:
                pos = Position(r, c)
                target = board.get_piece(pos)
                if target is None:
                    moves.append(pos)  # empty square, keep sliding
                elif target.color != self.color:
                    moves.append(pos)  # capture enemy, stop
                    break
                else:
                    break  # own piece, stop
                r += dr
                c += dc
        return moves


class King(Piece):
    """Moves one square in any direction (8 possible squares)."""

    DIRS = [(dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0)]

    def get_attack_squares(self, board: Board) -> list[Position]:
        moves = []
        for dr, dc in self.DIRS:
            pos = Position(self.position.row + dr, self.position.col + dc)
            if not pos.is_valid():
                continue
            target = board.get_piece(pos)
            if target is None or target.color != self.color:
                moves.append(pos)
        return moves

    @property
    def symbol(self) -> str:
        return "K" if self.color == Color.WHITE else "k"


class Queen(Piece):
    """Slides in all 8 directions. Pattern: Template Method — combines Rook + Bishop dirs."""

    DIRS = [(dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0)]

    def get_attack_squares(self, board: Board) -> list[Position]:
        return self._sliding_moves(board, self.DIRS)

    @property
    def symbol(self) -> str:
        return "Q" if self.color == Color.WHITE else "q"


class Rook(Piece):
    """Slides in 4 straight directions. Pattern: Template Method via _sliding_moves()."""

    DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1)]

    def get_attack_squares(self, board: Board) -> list[Position]:
        return self._sliding_moves(board, self.DIRS)

    @property
    def symbol(self) -> str:
        return "R" if self.color == Color.WHITE else "r"


class Bishop(Piece):
    """Slides in 4 diagonal directions. Pattern: Template Method via _sliding_moves()."""

    DIRS = [(1, 1), (1, -1), (-1, 1), (-1, -1)]

    def get_attack_squares(self, board: Board) -> list[Position]:
        return self._sliding_moves(board, self.DIRS)

    @property
    def symbol(self) -> str:
        return "B" if self.color == Color.WHITE else "b"


class Knight(Piece):
    """L-shaped jumps. The only piece that can jump over others."""

    OFFSETS = [
        (-2, -1), (-2, 1), (-1, -2), (-1, 2),
        (1, -2), (1, 2), (2, -1), (2, 1),
    ]

    def get_attack_squares(self, board: Board) -> list[Position]:
        moves = []
        for dr, dc in self.OFFSETS:
            pos = Position(self.position.row + dr, self.position.col + dc)
            if not pos.is_valid():
                continue
            target = board.get_piece(pos)
            if target is None or target.color != self.color:
                moves.append(pos)
        return moves

    @property
    def symbol(self) -> str:
        return "N" if self.color == Color.WHITE else "n"


class Pawn(Piece):
    """The tricky one. Attacks diagonally but moves forward.

    Key Design Decision — Two methods return DIFFERENT results:
      get_attack_squares(): diagonals ONLY (even if empty)
        → used by is_in_check(). A pawn threatens diagonal squares regardless.
      get_pseudo_legal_moves(): forward moves + diagonal captures (only if enemy there)
        → used by make_move() for actual movement.

    Without this split: King would think it's safe standing in front of a pawn
    (forward not in attack squares) or would avoid empty diagonal squares
    (diagonal in attack squares even though pawn can't actually move there).
    """

    def get_attack_squares(self, board: Board) -> list[Position]:
        """Diagonal attack squares ONLY. Even if empty — the pawn THREATENS these squares.
        This is what is_in_check() uses. A king can't stand here.
        """
        step = -1 if self.color == Color.WHITE else 1
        squares = []
        for dc in (-1, 1):
            pos = Position(self.position.row + step, self.position.col + dc)
            if pos.is_valid():
                squares.append(pos)
        return squares

    def get_pseudo_legal_moves(self, board: Board) -> list[Position]:
        """Forward movement + diagonal captures. The actual moves a pawn can make."""
        step = -1 if self.color == Color.WHITE else 1
        start_row = 6 if self.color == Color.WHITE else 1
        moves = []

        # One square forward (if empty)
        one_ahead = Position(self.position.row + step, self.position.col)
        if one_ahead.is_valid() and board.get_piece(one_ahead) is None:
            moves.append(one_ahead)

            # Two squares forward from starting row (if both empty)
            if self.position.row == start_row:
                two_ahead = Position(self.position.row + 2 * step, self.position.col)
                if two_ahead.is_valid() and board.get_piece(two_ahead) is None:
                    moves.append(two_ahead)

        # Diagonal captures (only if enemy piece there)
        for dc in (-1, 1):
            diag = Position(self.position.row + step, self.position.col + dc)
            if diag.is_valid():
                target = board.get_piece(diag)
                if target is not None and target.color != self.color:
                    moves.append(diag)

        return moves

    @property
    def symbol(self) -> str:
        return "P" if self.color == Color.WHITE else "p"
