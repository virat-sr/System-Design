"""Tests for chess LLD — move validation, check, checkmate, stalemate.

Run: python test_chess.py
     uv run python -X utf8 test_chess.py
"""

from models import Color, GameState, Position
from pieces import King, Queen, Rook, Bishop, Knight, Pawn
from board import Board
from game import Game


def test_pawn_forward():
    """Pawn moves one square forward, two from starting position."""
    board = Board()
    board.set_piece(Position(6, 4), Pawn(Color.WHITE, Position(6, 4)))
    pawn = board.get_piece(Position(6, 4))
    moves = pawn.get_pseudo_legal_moves(board)
    assert Position(5, 4) in moves, "Pawn should move one forward"
    assert Position(4, 4) in moves, "Pawn should move two forward from start"
    print("  ✅ test_pawn_forward")


def test_pawn_attack_vs_move():
    """Pawn attacks diagonally but moves forward — the key split."""
    board = Board()
    pawn = Pawn(Color.WHITE, Position(4, 4))
    board.set_piece(Position(4, 4), pawn)

    # Attack squares are diagonal regardless of what's there
    attacks = pawn.get_attack_squares(board)
    assert Position(3, 3) in attacks, "Pawn attacks diagonal left"
    assert Position(3, 5) in attacks, "Pawn attacks diagonal right"
    assert Position(3, 4) not in attacks, "Pawn does NOT attack forward"

    # Pseudo-legal moves: forward (if empty), diagonal (only if enemy)
    moves = pawn.get_pseudo_legal_moves(board)
    assert Position(3, 4) in moves, "Pawn moves forward"
    assert Position(3, 3) not in moves, "Pawn can't move diagonal without enemy"

    # Place enemy on diagonal
    board.set_piece(Position(3, 3), Pawn(Color.BLACK, Position(3, 3)))
    moves2 = pawn.get_pseudo_legal_moves(board)
    assert Position(3, 3) in moves2, "Pawn captures diagonal enemy"
    print("  ✅ test_pawn_attack_vs_move")


def test_rook_sliding():
    """Rook slides in straight lines, stops at pieces."""
    board = Board()
    rook = Rook(Color.WHITE, Position(4, 4))
    board.set_piece(Position(4, 4), rook)
    # Friendly blocker
    board.set_piece(Position(4, 6), Pawn(Color.WHITE, Position(4, 6)))
    # Enemy to capture
    board.set_piece(Position(2, 4), Pawn(Color.BLACK, Position(2, 4)))

    moves = rook.get_attack_squares(board)
    assert Position(4, 5) in moves, "Rook slides right"
    assert Position(4, 6) not in moves, "Rook blocked by own piece"
    assert Position(2, 4) in moves, "Rook captures enemy"
    assert Position(1, 4) not in moves, "Rook stops after capture"
    print("  ✅ test_rook_sliding")


def test_knight_jump():
    """Knight jumps in L-shape, ignores pieces in between."""
    board = Board()
    knight = Knight(Color.WHITE, Position(4, 4))
    board.set_piece(Position(4, 4), knight)
    # Surround with own pieces — knight should jump over them
    for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
        board.set_piece(
            Position(4 + dr, 4 + dc),
            Pawn(Color.WHITE, Position(4 + dr, 4 + dc)),
        )

    moves = knight.get_attack_squares(board)
    assert len(moves) == 8, f"Knight should have 8 moves from center, got {len(moves)}"
    assert Position(2, 3) in moves
    assert Position(2, 5) in moves
    print("  ✅ test_knight_jump")


def test_is_in_check():
    """King is in check when attacked by opponent piece."""
    board = Board()
    board.set_piece(Position(0, 4), King(Color.BLACK, Position(0, 4)))
    board.set_piece(Position(7, 4), Rook(Color.WHITE, Position(7, 4)))  # attacks along column

    assert board.is_in_check(Color.BLACK), "Black king should be in check from Rook"
    assert not board.is_in_check(Color.WHITE), "White has no king, not in check"
    print("  ✅ test_is_in_check")


def test_cant_move_into_check():
    """Game.make_move rejects moves that leave own king in check."""
    board = Board()
    # White king at e1, Black rook at a1 (controls rank 1 = row 7)
    board.set_piece(Position(7, 4), King(Color.WHITE, Position(7, 4)))
    board.set_piece(Position(0, 4), King(Color.BLACK, Position(0, 4)))
    board.set_piece(Position(7, 0), Rook(Color.BLACK, Position(7, 0)))

    game = Game(board)
    # King can't move to d1 (still on rank 1, rook attacks)
    result = game.make_move(Position(7, 4), Position(7, 3))
    assert not result, "King should not be able to move into check"

    # King CAN move to e2 (escapes the rank)
    result2 = game.make_move(Position(7, 4), Position(6, 4))
    assert result2, "King should escape upward"
    print("  ✅ test_cant_move_into_check")


def test_checkmate():
    """Back-rank mate: Rook delivers checkmate, king has no escape."""
    board = Board()
    # Black king boxed in at a8
    board.set_piece(Position(0, 0), King(Color.BLACK, Position(0, 0)))
    # Black pawns block escape
    board.set_piece(Position(1, 0), Pawn(Color.BLACK, Position(1, 0)))
    board.set_piece(Position(1, 1), Pawn(Color.BLACK, Position(1, 1)))
    # White rook delivers mate on rank 8 (row 0)
    board.set_piece(Position(0, 7), Rook(Color.WHITE, Position(0, 7)))
    # White king somewhere safe
    board.set_piece(Position(7, 4), King(Color.WHITE, Position(7, 4)))

    game = Game(board)
    # It's White's turn, rook already on a8 rank — but let's set it up properly
    # Actually the rook is already giving check. Let's make it Black's turn.
    game.current_color = Color.BLACK

    # Black has no legal moves — king is in check and boxed in
    assert board.is_in_check(Color.BLACK), "Black should be in check"
    assert not game._has_legal_moves(Color.BLACK), "Black should have no legal moves"
    print("  ✅ test_checkmate")


def test_stalemate():
    """Stalemate: king NOT in check but no legal moves. Draw."""
    board = Board()
    # Black king at a8
    board.set_piece(Position(0, 0), King(Color.BLACK, Position(0, 0)))
    # White queen at b6 — doesn't check the king but controls all escape squares
    board.set_piece(Position(2, 1), Queen(Color.WHITE, Position(2, 1)))
    # White king at c6
    board.set_piece(Position(2, 2), King(Color.WHITE, Position(2, 2)))

    game = Game(board)
    game.current_color = Color.BLACK

    assert not board.is_in_check(Color.BLACK), "Black should NOT be in check"
    assert not game._has_legal_moves(Color.BLACK), "Black should have no legal moves"
    # This is stalemate, not checkmate
    print("  ✅ test_stalemate")


def test_standard_setup():
    """Standard setup has 32 pieces in correct positions."""
    board = Board.standard_setup()
    assert len(board.get_pieces(Color.WHITE)) == 16
    assert len(board.get_pieces(Color.BLACK)) == 16
    # White king at e1
    assert isinstance(board.get_piece(Position(7, 4)), King)
    # Black queen at d8
    assert isinstance(board.get_piece(Position(0, 3)), Queen)
    print("  ✅ test_standard_setup")


def test_full_game_scholars_mate():
    """Scholar's mate: 4-move checkmate.
    1. e4 e5  2. Bc4 Nc6  3. Qh5 Nf6  4. Qxf7# checkmate
    """
    game = Game()

    moves = [
        ("e2", "e4"), ("e7", "e5"),   # 1. e4 e5
        ("f1", "c4"), ("b8", "c6"),   # 2. Bc4 Nc6
        ("d1", "h5"), ("g8", "f6"),   # 3. Qh5 Nf6
        ("h5", "f7"),                  # 4. Qxf7# checkmate
    ]

    for move in moves:
        from_pos = parse_pos(move[0])
        to_pos = parse_pos(move[1])
        result = game.make_move(from_pos, to_pos)
        assert result, f"Move {move[0]}→{move[1]} should succeed"

    assert game.state == GameState.WHITE_WINS, f"Should be checkmate, got {game.state}"
    print("  ✅ test_full_game_scholars_mate")


def parse_pos(s: str) -> Position:
    col = ord(s[0]) - ord("a")
    row = 8 - int(s[1])
    return Position(row, col)


if __name__ == "__main__":
    print("\n🧪 Chess LLD Tests")
    print("=" * 40)
    test_pawn_forward()
    test_pawn_attack_vs_move()
    test_rook_sliding()
    test_knight_jump()
    test_is_in_check()
    test_cant_move_into_check()
    test_checkmate()
    test_stalemate()
    test_standard_setup()
    test_full_game_scholars_mate()
    print("\n🎉 All tests passed!")
