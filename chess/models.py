"""Domain models for Chess LLD.

Design Patterns:
  - Value Object:  Position (immutable, identity = row + col)
  - Enum:          Color, GameState (type-safe constants)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto


class Color(Enum):
    """Player color. Has opponent() for toggling turns."""

    WHITE = auto()
    BLACK = auto()

    def opponent(self) -> Color:
        return Color.BLACK if self == Color.WHITE else Color.WHITE

    def __str__(self) -> str:
        return self.name.capitalize()


class GameState(Enum):
    """
    State Machine for the game:
      IN_PROGRESS → WHITE_WINS | BLACK_WINS | DRAW
    """

    IN_PROGRESS = auto()
    WHITE_WINS = auto()
    BLACK_WINS = auto()
    DRAW = auto()


@dataclass(frozen=True)
class Position:
    """Immutable board position. Row 0 = top (Black's back rank), Row 7 = bottom (White's back rank).

    Pattern: Value Object — identity is (row, col), immutable, usable as dict key.
    """

    row: int
    col: int

    def is_valid(self) -> bool:
        return 0 <= self.row < 8 and 0 <= self.col < 8

    def __str__(self) -> str:
        col_letter = chr(ord("a") + self.col)
        row_number = 8 - self.row
        return f"{col_letter}{row_number}"
