"""Stream-parser for GRID League of Legends series event feeds.

Reads a single compressed `.jsonl.zst` series feed using streaming Zstandard
decompression (never loads the whole archive into RAM) and reconstructs:

  * tournament / event, stage, scheduled start (optional `--series-csv` enrichment)
  * teams, game sequence, per-game patch (optional `--games-csv` enrichment)
  * pick/ban order per game (draft actions)
  * champions consumed across games (for Fearless Draft carryover checks)
  * player / character assignments per game
  * whether explicit lane/role tags exist (they do NOT — roles must be inferred)
  * `valid` flag detection and multi-session handling (`sequenceNumber` resets to 1)
  * chronological UTC filtering helper (`filter_before_utc`) for zero future leakage

Usage:
    python inspect_series.py <path_to_events_file.zst> [--series-csv PATH] [--games-csv PATH]

Environment:
    STL_DATA_DIR  — optional override for the GRID data repo root
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

try:  # Python 3.14+
    from compression import zstd  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - fallback for older Python
    import zstandard as zstd  # type: ignore[no-redef]


def parse_utc_iso(ts: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string (supporting trailing 'Z')."""
    normalized = ts.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def filter_before_utc(
    records: Iterable[dict],
    cutoff_iso: str,
    timestamp_key: str = "scheduled_start",
) -> list[dict]:
    """Return only records strictly earlier than `cutoff_iso` (record_ts < cutoff_ts).

    Records missing the timestamp field or with timestamps >= cutoff are excluded
    to guarantee zero future leakage.
    """
    cutoff = parse_utc_iso(cutoff_iso)
    kept: list[dict] = []
    for record in records:
        ts_val = record.get(timestamp_key)
        if not ts_val:
            continue
        if parse_utc_iso(str(ts_val)) < cutoff:
            kept.append(record)
    return kept


def load_series_metadata(series_csv: str | Path | None, series_id: str | None) -> dict:
    """Look up event, stage, and scheduled_start for `series_id` in `series.csv`."""
    if not series_csv or not series_id:
        return {}
    path = Path(series_csv)
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if str(row.get("series_id", "")).strip() == str(series_id):
                return {
                    "event": row.get("event") or None,
                    "stage": row.get("stage") or None,
                    "scheduled_start": row.get("scheduled_start") or None,
                }
    return {}


def load_games_metadata(
    games_csv: str | Path | None,
    series_id: str | None,
) -> tuple[dict[int, dict], dict]:
    """Look up per-game patch metadata for a LoL series in `meta/games.csv`.

    Returns (by_game_number, stats_dict).
    """
    if not games_csv or not series_id:
        return {}, {"games_csv_checked": False, "has_non_null_patch": False}
    path = Path(games_csv)
    if not path.is_file():
        return {}, {"games_csv_checked": False, "has_non_null_patch": False}

    by_game: dict[int, dict] = {}
    lol_total = 0
    lol_with_patch = 0
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("title") != "lol":
                continue
            lol_total += 1
            patch_val = (row.get("patch") or "").strip()
            if patch_val:
                lol_with_patch += 1
            if str(row.get("series_id", "")).strip() != str(series_id):
                continue
            try:
                gn = int(row.get("game_number", 0))
            except (TypeError, ValueError):
                continue
            # Prefer valid session if multiple sessions exist for the same game number
            session_valid = str(row.get("session_valid", "")).lower() == "true"
            if gn not in by_game or (session_valid and not by_game[gn]["session_valid"]):
                by_game[gn] = {
                    "patch": patch_val or None,
                    "started_at": row.get("started_at") or None,
                    "session": row.get("session") or None,
                    "session_valid": session_valid,
                }

    return by_game, {
        "games_csv_checked": True,
        "has_non_null_patch": lol_with_patch > 0,
        "lol_games_total": lol_total,
        "lol_games_with_patch": lol_with_patch,
    }


def stream_jsonl_zst(path: str | Path):
    """Yield JSON-decoded envelopes from a .jsonl.zst file, streaming line by line."""
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def parse_envelopes(
    envelopes: Iterable[dict],
    series_csv: str | Path | None = None,
    games_csv: str | Path | None = None,
) -> dict:
    """Reconstruct a LoL series summary from an iterable of event envelopes.

    Handles multi-session feeds (where `sequenceNumber` resets to 1, e.g. series
    `2885343`) without duplicating games, and explicitly flags `valid: false` series.
    """
    series_id = None
    event_name = None
    stage = None
    series_format = None
    scheduled_start = None
    teams: list[dict] = []
    games: list[dict] = []
    all_champions_by_game: list[list[str]] = []
    draft_actions_by_game: list[list[dict]] = []
    explicit_role_tags = False
    first_occurred_at = None
    last_occurred_at = None

    # Track feed sessions independently so a sequenceNumber reset selects the best
    # valid session instead of overwriting valid data with an empty trailing fragment.
    sessions: list[dict] = []
    current_session: dict | None = None
    prev_seq: int | None = None

    for envelope in envelopes:
        series_id = envelope.get("seriesId") or series_id
        occurred_at = envelope.get("occurredAt")
        if occurred_at:
            if first_occurred_at is None or occurred_at < first_occurred_at:
                first_occurred_at = occurred_at
            if last_occurred_at is None or occurred_at > last_occurred_at:
                last_occurred_at = occurred_at

        seq = envelope.get("sequenceNumber")
        is_new_session = (
            current_session is None
            or (
                isinstance(seq, int)
                and isinstance(prev_seq, int)
                and seq == 1
                and prev_seq > 1
            )
            or any(e.get("type") == "grid-started-feed" for e in envelope.get("events", []))
            and current_session.get("has_events", False)
        )
        if is_new_session:
            current_session = {"full_state": None, "has_events": False, "session_index": len(sessions) + 1}
            sessions.append(current_session)
        assert current_session is not None
        current_session["has_events"] = True
        if isinstance(seq, int):
            prev_seq = seq

        for event in envelope.get("events", []):
            series_state = event.get("seriesState") or {}
            if event.get("includesFullState") and series_state:
                current_session["full_state"] = series_state

    # Select best session: prefer valid session with the most games, then most games overall.
    candidates = [s for s in sessions if s.get("full_state")]
    selected_session = None
    if candidates:
        selected_session = max(
            candidates,
            key=lambda s: (
                bool(s["full_state"].get("valid", True)),
                len(s["full_state"].get("games", [])),
                -s["session_index"],
            ),
        )
    final_full_state = selected_session["full_state"] if selected_session else None
    series_valid = bool(final_full_state.get("valid", True)) if final_full_state else False

    # Enrich metadata from optional CSVs
    series_meta = load_series_metadata(series_csv, series_id)
    games_meta, games_csv_stats = load_games_metadata(games_csv, series_id)

    event_name = series_meta.get("event")
    stage = series_meta.get("stage")
    scheduled_start = series_meta.get("scheduled_start")

    if final_full_state:
        title = final_full_state.get("title")
        if not event_name:
            event_name = title.get("name") if isinstance(title, dict) else title
        series_format = final_full_state.get("format")
        if not stage:
            stage = series_format

        series_teams = final_full_state.get("teams", [])
        teams = [
            {"name": t.get("name"), "side": t.get("side"), "score": t.get("score")}
            for t in series_teams
        ]

        # Deduplicate games by game id (or sequence number fallback)
        seen_game_ids: set[str] = set()
        for idx, game in enumerate(final_full_state.get("games", []), start=1):
            gid = str(game.get("id") or f"game-{idx}")
            if gid in seen_game_ids:
                continue
            seen_game_ids.add(gid)

            gn = int(game.get("sequenceNumber") or game.get("game_number") or len(games) + 1)
            draft_actions = game.get("draftActions", [])
            picks = [
                a["draftable"]["name"]
                for a in draft_actions
                if a.get("type") == "pick"
            ]
            bans = [
                a["draftable"]["name"]
                for a in draft_actions
                if a.get("type") == "ban"
            ]
            draft_actions_by_game.append(draft_actions)
            all_champions_by_game.append(picks)

            game_teams = []
            for t in game.get("teams", []):
                players = t.get("players", [])
                for p in players:
                    if p.get("roles"):
                        explicit_role_tags = True
                game_teams.append({
                    "name": t.get("name"),
                    "side": t.get("side"),
                    "score": t.get("score"),
                    "won": t.get("won"),
                    "players": [
                        {
                            "player_name": p.get("name"),
                            "character_name": (p.get("character") or {}).get("name"),
                            "roles": p.get("roles", []),
                        }
                        for p in players
                    ],
                })

            map_info = game.get("map") or {}
            csv_patch = (games_meta.get(gn) or {}).get("patch")
            games.append({
                "game_number": gn,
                "game_id": gid,
                "map": map_info.get("name"),
                "patch": map_info.get("patch") or csv_patch,
                "picks": picks,
                "bans": bans,
                "teams": game_teams,
                "draft_action_count": len(draft_actions),
            })

    champions_consumed = sorted({c for picks in all_champions_by_game for c in picks})

    fearless_carryover_violation = None
    if len(all_champions_by_game) > 1:
        seen: set[str] = set()
        for gi, picks in enumerate(all_champions_by_game, 1):
            for c in picks:
                if c in seen:
                    fearless_carryover_violation = {"game": gi, "champion": c}
                    break
                seen.add(c)
            if fearless_carryover_violation:
                break

    return {
        "series_id": series_id,
        "event": event_name,
        "stage": stage,
        "format": series_format,
        "scheduled_start": scheduled_start,
        "valid": series_valid,
        "skipped_invalid": not series_valid,
        "session_count": len(sessions),
        "selected_session": selected_session["session_index"] if selected_session else None,
        "teams": teams,
        "game_count": len(games),
        "games": games,
        "champions_consumed": champions_consumed,
        "draft_actions_by_game": draft_actions_by_game,
        "first_occurred_at": first_occurred_at,
        "last_occurred_at": last_occurred_at,
        "explicit_role_tags": explicit_role_tags,
        "fearless_carryover_violation": fearless_carryover_violation,
        "final_full_state_present": final_full_state is not None,
        "games_csv_stats": games_csv_stats,
    }


def parse_series(
    path: str | Path,
    series_csv: str | Path | None = None,
    games_csv: str | Path | None = None,
) -> dict:
    """Stream-parse a `.jsonl.zst` GRID LoL series feed."""
    return parse_envelopes(
        stream_jsonl_zst(path),
        series_csv=series_csv,
        games_csv=games_csv,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stream-parse a GRID LoL series .jsonl.zst feed."
    )
    parser.add_argument("feed_path", help="Path to events_<seriesId>_grid.jsonl.zst")
    parser.add_argument(
        "--series-csv",
        default=None,
        help="Optional path to lol/series.csv for event/stage/scheduled_start enrichment",
    )
    parser.add_argument(
        "--games-csv",
        default=None,
        help="Optional path to meta/games.csv for patch enrichment",
    )
    args = parser.parse_args(argv)

    summary = parse_series(
        args.feed_path,
        series_csv=args.series_csv,
        games_csv=args.games_csv,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
