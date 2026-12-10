# Chess LLD — System Design Plan

> **Language:** Python (pure stdlib, no deps)
> **Started:** 2026-12-09

---

## Phase 1: Domain Models + Piece Hierarchy

### Concepts
- [ ] Interface polymorphism — each piece implements its own movement
- [ ] Two-layer validation — attack squares (geometry) vs legal moves (clone + check filter)
- [ ] Pawn split — attacks diagonally, moves forward
- [ ] Template method — sliding pieces (Rook/Bishop/Queen) share ray logic

### Code
- [ ] `models.py` — Position, Color, GameState
- [ ] `pieces.py` — Piece ABC + King, Queen, Rook, Bishop, Knight, Pawn

---

## Phase 2: Board + Check Detection

### Concepts
- [ ] Sparse map representation (max 32 entries)
- [ ] Board cloning for legality simulation
- [ ] is_in_check using opponent's attack squares (no recursion)

### Code
- [ ] `board.py` — Board class (get/set/move piece, clone, is_in_check, standard_setup)

---

## Phase 3: Game Rules

### Concepts
- [ ] MakeMove with legality filter (clone → simulate → check own king)
- [ ] Checkmate vs stalemate (same condition, check king status)
- [ ] has_legal_moves iteration

### Code
- [ ] `game.py` — Game class (make_move, checkmate/stalemate detection)

---

## Phase 4: Interactive Demo + Documentation

- [ ] `main.py` — Interactive CLI: play chess, see board, make moves
- [ ] `test_chess.py` — Tests for move validation, check, checkmate, stalemate
- [ ] `README.md` — Full LLD design doc
- [ ] `WALKTHROUGH.md` — Run guide
- [ ] `LEARNING-LOG.md` — Q&A, patterns, references

---

## Design Patterns

| Pattern | Where | Why |
|---------|-------|-----|
| Polymorphism | 6 Piece subclasses | Each piece overrides movement geometry |
| Template Method | `_sliding_moves()` in base | Rook/Bishop/Queen share ray traversal |
| Factory | `Board.standard_setup()` | Encapsulates initial piece placement |
| Open/Closed | Piece ABC | Add new piece = new subclass, no existing code changes |
| Memento (optional) | Board clone | Simulate legality without mutating real state |
