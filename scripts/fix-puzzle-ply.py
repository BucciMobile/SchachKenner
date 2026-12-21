#!/usr/bin/env python3
"""fix-puzzle-ply.py — one-off repair of the daily-puzzle dataset (off-by-one ply).

Bug: the lichess bulk CSV's FEN column is the position ONE PLY BEFORE the actual
puzzle position, and its Moves column starts with the opponent's last move
(lichess API `puzzle.lastMove`), followed by the real solution. The first build
kept FEN/Moves verbatim, so every puzzle asked the solver to replay the
opponent's last move and was then mated by the auto-reply (e.g. puzzle 0Ipka:
stored FEN `... b ...` + moves [d2d1q, c7g7] -> "Black to move, play d1=Q, then
Qxg7# mates you"; the real puzzle is lichess fen `... w ...`, solution [c7g7]).

Fix: for every entry, push moves[0] onto the board, then use the resulting FEN,
the new side to move (the solver) and the remaining moves (the solution).
SAN is recomputed from the corrected position. PGNs are regenerated with the
same headers (original Date header is preserved); manifest SHA-256 is updated.

Usage: python3 scripts/fix-puzzle-ply.py [--repo .]
Requires: python-chess
"""
import argparse
import hashlib
import json
import os
import sys

import chess
import chess.pgn

LEVELS = ["easy", "medium", "hard"]
LEVEL_LABEL = {"easy": "Leicht", "medium": "Mittel", "hard": "Schwer"}
FIX_DATE = "2026-12-21"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fix_entry(entry):
    """Shift one ply forward: stored FEN is one ply before the real puzzle position
    and moves[0] is the opponent's last move. Returns corrected fen/side/moves/san."""
    board = chess.Board(entry["fen"])
    moves = list(entry["moves"])
    if not moves:
        raise ValueError("empty moves")
    first = chess.Move.from_uci(moves[0])
    if first not in board.legal_moves:
        raise ValueError(f"moves[0] {moves[0]} not legal in stored fen")
    board.push(first)  # opponent's last move -> real puzzle position
    fen = board.fen()
    side = "w" if board.turn else "b"
    rest = moves[1:]
    if not rest:
        raise ValueError("no solution move left after dropping lastMove")
    sans = []
    for uci in rest:
        mv = chess.Move.from_uci(uci)
        if mv not in board.legal_moves:
            raise ValueError(f"solution move {uci} illegal after fix")
        sans.append(board.san(mv))
        board.push(mv)
    return {"fen": fen, "side": side, "moves": rest, "san": sans}


def puzzle_pgn(pid, level, entry, date_header):
    game = chess.pgn.Game()
    game.headers["Event"] = "SchachKenner Daily Puzzle"
    game.headers["Site"] = "https://github.com/BucciMobile/SchachKenner"
    game.headers["Date"] = date_header
    game.headers["Round"] = "?"
    game.headers["White"] = "?"
    game.headers["Black"] = "?"
    game.headers["Result"] = "*"
    game.headers["PuzzleId"] = pid
    game.headers["Difficulty"] = level
    game.headers["Rating"] = str(entry["rating"])
    if entry["themes"]:
        game.headers["Themes"] = entry["themes"]
    if entry["gameUrl"]:
        game.headers["GameUrl"] = entry["gameUrl"]
    game.headers["Solution"] = " ".join(entry["moves"])
    game.headers["SolutionSAN"] = " ".join(entry["san"])
    board = chess.Board(entry["fen"])
    game.setup(board)
    node = game
    for uci in entry["moves"]:
        node = node.add_main_variation(chess.Move.from_uci(uci))
    return str(game).rstrip() + "\n"


def main():
    ap = argparse.ArgumentParser()
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(here, "..")))
    args = ap.parse_args()
    puzzles_dir = os.path.join(args.repo, "data", "puzzles")
    pgn_dir = os.path.join(args.repo, "data", "pgn", "puzzles")

    total = 0
    for lv in LEVELS:
        level_file = os.path.join(puzzles_dir, f"{lv}.json")
        with open(level_file, encoding="utf-8") as fh:
            data = json.load(fh)
        changed = 0
        for pid, entry in data["puzzles"].items():
            fixed = fix_entry(entry)
            if fixed["fen"] != entry["fen"] or fixed["moves"] != entry["moves"]:
                changed += 1
            entry["fen"] = fixed["fen"]
            entry["side"] = fixed["side"]
            entry["moves"] = fixed["moves"]
            entry["san"] = fixed["san"]
            # regenerate PGN, keep original Date header
            pgn_path = os.path.join(args.repo, entry["pgn"])
            date_header = "????.??.??"
            if os.path.exists(pgn_path):
                with open(pgn_path, encoding="utf-8") as fh:
                    old = chess.pgn.read_game(fh)
                if old and old.headers.get("Date"):
                    date_header = old.headers["Date"]
            with open(pgn_path, "w", encoding="utf-8") as fh:
                fh.write(puzzle_pgn(pid, lv, entry, date_header))
            total += 1
        with open(level_file, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
        print(f"  {lv}: {changed}/{len(data['puzzles'])} entries shifted one ply")

    # manifest: update hashes + fix note
    manifest_path = os.path.join(puzzles_dir, "manifest.json")
    with open(manifest_path, encoding="utf-8") as fh:
        manifest = json.load(fh)
    for f in ["index.json", "easy.json", "medium.json", "hard.json"]:
        manifest["sha256"][f] = sha256_file(os.path.join(puzzles_dir, f))
    manifest["plyFix"] = {"date": FIX_DATE, "note": "CSV FEN/Moves were one ply early (opponent lastMove included); entries shifted to the real puzzle position (side to move = solver, moves = solution only)"}
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    print(f"  total entries fixed: {total}; manifest updated")


if __name__ == "__main__":
    main()
