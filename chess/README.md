# Chess (Low-Level Design)

Playable terminal chess. Demonstrates OOP patterns: polymorphism, template method, factory, open/closed principle.

## Run

```bash
cd chess

# Play interactive chess
python main.py
# Windows terminal (for Unicode pieces):
uv run python -X utf8 main.py

# Run tests (move validation, check, checkmate, stalemate, Scholar's mate)
python test_chess.py
```

## What Each File Does

| File | What | Key Concept |
|------|------|-------------|
| `models.py` | Position, Color, GameState enums/dataclasses | Domain modeling |
| `pieces.py` | Piece ABC + King, Queen, Rook, Bishop, Knight, Pawn | Polymorphism — each piece overrides movement; template method for sliding pieces |
| `board.py` | Board (sparse dict), clone, check detection | Attack squares → check detection without recursion |
| `game.py` | Make move with legality filter, checkmate/stalemate | Clone board → simulate → check own king |
| `main.py` | Interactive CLI: algebraic notation (e2 e4) | - |
| `test_chess.py` | 10 tests including Scholar's mate (4-move checkmate) | - |

## What Tests Cover

- Pawn forward movement + diagonal capture split
- Rook sliding + blocking by friendly/enemy pieces
- Knight L-shape jumping over pieces
- Check detection (rook attacking king along column)
- Can't move into check (legality filter)
- Back-rank checkmate (king boxed in by own pawns)
- Stalemate (no legal moves but not in check)
- Standard setup (32 pieces, correct positions)
- Full game: Scholar's mate in 7 moves

## Design Patterns

| Pattern | Where | Why |
|---------|-------|-----|
| Polymorphism | 6 Piece subclasses | Each overrides movement geometry |
| Template Method | `_sliding_moves()` | Rook/Bishop/Queen share ray traversal |
| Factory | `Board.standard_setup()` | Encapsulates initial placement |
| Open/Closed | Piece ABC | New piece = new subclass, no changes to existing code |

## No Dependencies

Pure stdlib. No `pyproject.toml` deps needed.
