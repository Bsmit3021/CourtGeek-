"""Write parsed ESPN player observations into the CourtGeek tables.

    from backend.services.data.player_box import parse_box_score
    from backend.services.data.player_ingest import ingest_box_score

    result = ingest_box_score(warehouse, parse_box_score(payload),
                              fetched_at="2026-10-28T05:00:00+00:00")

No network and no parsing: this takes a `ParsedBoxScore` and a warehouse,
and the only thing it decides is what may be written.

**Only completed games are written.** `courtgeek_player_games` has no
column saying whether a line is final, so a row in it is a historical
fact — which is what L3/L5/L10 and opponent history read. Storing a live
line would put a score that is still moving into the same table those
queries scan, and nothing in the schema could tell them apart. A game in
progress is therefore skipped with `reason="not_final"`, and the live box
score on `/games/[id]` keeps coming from the request-time ESPN path it
already uses. Persisting live lines would need a v5 column; it is not
needed for R0 and is not done here.

Completion is read from `ParsedBoxScore.is_final`, which is ESPN's own
`status.type` — never from the tipoff having passed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from backend.services.data.player_box import (
    HASH_VERSION,
    ParsedBoxScore,
    PlayerGameRecord,
)
from backend.services.data.warehouse import Warehouse


class IngestError(ValueError):
    """An observation that cannot be written honestly.

    Raised for an identity the warehouse cannot resolve and for a line
    whose participation evidence contradicts itself. Both abort the whole
    game: a box score half-written is worse than one not written, because
    the half that landed looks complete.
    """


@dataclass
class IngestResult:
    game_id: str
    final: bool
    #: None when the game was written; otherwise why it was not.
    reason: Optional[str] = None
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    #: Lines the provider published with neither a DNP nor any statistic.
    coverage_gaps: List[str] = field(default_factory=list)
    #: Lines omitted because the provider gave no usable athlete id and the
    #: line shows no participation, as `espn_team_id:label:reason`. The rest
    #: of the game is stored; these are identity omissions, not failures.
    identity_omissions: List[str] = field(default_factory=list)
    #: Superseded observations copied into the correction history.
    corrections_archived: int = 0
    athletes_seen: int = 0

    @property
    def written(self) -> int:
        return self.inserted + self.updated

    @property
    def skipped(self) -> bool:
        return self.reason is not None


_LINE_COLUMNS = (
    "game_id", "provider", "athlete_id", "team_id", "opponent_team_id",
    "date_utc", "season", "season_type", "did_not_play", "dnp_reason",
    "starter", "ejected", "minutes", "pts", "reb", "ast",
    "source", "source_hash", "observed_at", "fetched_at",
    # How many storable lines the payload carried. Identical on every row
    # of a game, which is the point: it lets a later run ask whether the
    # game is whole without re-fetching it.
    "source_line_count",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _resolve_team(warehouse: Warehouse, espn_id: str, *, what: str, game_id: str) -> int:
    """ESPN's team id through `teams.espn_id`, or refuse.

    `teams.espn_id` is `NOT NULL UNIQUE`, so a hit is unambiguous by
    construction. A miss means the franchise was never ingested, and
    inventing a `teams` row from a box score would create exactly the
    permanent junk row `is_placeholder` exists to refuse.
    """
    team_id = warehouse.team_id_for_espn(espn_id)
    if team_id is None:
        raise IngestError(
            f"game {game_id}: no teams row for ESPN {what} id {espn_id!r}; "
            "ingest the franchise before its player lines"
        )
    return team_id


def _classify(line: PlayerGameRecord, game_id: str) -> str:
    """"store", "skip", or raise.

    The four cases in the observation policy, in the order they can be
    told apart.
    """
    if line.did_not_play and line.statistics_observed:
        # The provider said the player sat and also reported what he did.
        # Either could be the truth and nothing here can choose, so the
        # game is refused rather than resolved by preference.
        raise IngestError(
            f"game {game_id} athlete {line.athlete_id}: contradictory evidence — "
            f"did_not_play with statistics "
            f"(min={line.minutes}, pts={line.pts}, reb={line.reb}, ast={line.ast})"
        )
    if line.did_not_play:
        return "store"
    if line.participation_unconfirmed:
        # Zeros beside unpublished minutes, with no DNP flag: the provider
        # has not said whether he played. Stored as a played game it would
        # enter the L3/L5/L10 windows; stored as a DNP it would invent a
        # flag ESPN did not set. A gap is the only honest record.
        return "skip"
    if line.statistics_observed:
        return "store"
    # Neither. Not a DNP, not a line — the provider published the player
    # and said nothing about him. Recorded as a gap, never as zeros.
    return "skip"


def ingest_box_score(
    warehouse: Warehouse,
    parsed: ParsedBoxScore,
    *,
    fetched_at: str,
    observed_at: Optional[str] = None,
) -> IngestResult:
    """Persist one completed game's player lines.

    `fetched_at` is when the payload was retrieved from ESPN, supplied by
    whatever did the retrieving. `observed_at` is when this row was
    recorded here, defaulting to now. **Both are local clocks.** ESPN
    publishes no per-observation timestamp, so neither may be read as the
    provider's own as-of time, and no such field is stored.

    Everything happens in one transaction: either the whole box score
    lands or none of it does.
    """
    result = IngestResult(game_id=parsed.game_id, final=parsed.is_final)
    result.identity_omissions = [
        f"{u.espn_team_id}:{u.label or '?'}:{u.reason}" for u in parsed.unidentified
    ]
    if not parsed.is_final:
        result.reason = "not_final"
        return result
    if not parsed.has_player_coverage:
        result.reason = "no_player_coverage"
        return result

    observed_at = observed_at or _now()
    athletes = {(a.provider, a.athlete_id): a for a in parsed.athletes}

    # Resolve and classify everything before opening the write. A refusal
    # found halfway through would roll back anyway, but failing first keeps
    # the transaction short and the error free of partial-write noise.
    pending: List[Tuple[PlayerGameRecord, int, Optional[int]]] = []
    for line in parsed.lines:
        if _classify(line, parsed.game_id) == "skip":
            result.coverage_gaps.append(line.athlete_id)
            continue
        team_id = _resolve_team(
            warehouse, line.espn_team_id, what="team", game_id=parsed.game_id
        )
        opponent_id = (
            _resolve_team(
                warehouse, line.espn_opponent_team_id,
                what="opponent", game_id=parsed.game_id,
            )
            if line.espn_opponent_team_id is not None
            else None
        )
        if opponent_id is not None and opponent_id == team_id:
            raise IngestError(
                f"game {parsed.game_id} athlete {line.athlete_id}: team and "
                f"opponent both resolve to team_id {team_id}"
            )
        pending.append((line, team_id, opponent_id))

    if not pending:
        result.reason = "no_storable_lines"
        return result

    line_count = len(pending)

    # The whole prior row, because a changed hash means it is archived
    # before being replaced and the archive holds the row as persisted.
    existing = {
        row["athlete_id"]: row
        for row in warehouse.conn.execute(
            "SELECT * FROM courtgeek_player_games "
            "WHERE game_id = ? AND provider = 'espn'",
            (parsed.game_id,),
        )
    }

    with warehouse.transaction() as conn:
        for line, team_id, opponent_id in pending:
            athlete = athletes[(line.provider, line.athlete_id)]
            conn.execute(
                """
                INSERT INTO courtgeek_athletes
                    (provider, athlete_id, guid, display_name, short_name,
                     first_seen_utc, last_seen_utc)
                VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(provider, athlete_id) DO UPDATE SET
                    guid = COALESCE(excluded.guid, courtgeek_athletes.guid),
                    display_name = excluded.display_name,
                    short_name = COALESCE(excluded.short_name,
                                          courtgeek_athletes.short_name),
                    last_seen_utc = MAX(courtgeek_athletes.last_seen_utc,
                                        excluded.last_seen_utc)
                """,
                (athlete.provider, athlete.athlete_id, athlete.guid,
                 athlete.display_name, athlete.short_name,
                 line.date_utc, line.date_utc),
            )
            result.athletes_seen += 1

            previous = existing.get(line.athlete_id)
            if previous is not None and previous["source_hash"] == line.source_hash:
                # Same observation. Rewriting it would move observed_at and
                # make a no-op look like a correction in the audit trail.
                result.unchanged += 1
                if previous["source_line_count"] != line_count:
                    # Rows written before v6 carry no count, so the game
                    # would look incomplete forever. Stamping it is not a
                    # correction: no observation changed.
                    conn.execute(
                        "UPDATE courtgeek_player_games SET source_line_count = ? "
                        "WHERE provider = ? AND athlete_id = ? AND game_id = ?",
                        (line_count, line.provider, line.athlete_id, line.game_id),
                    )
                continue

            if previous is not None:
                # A different hash for a line already stored is a
                # correction. The superseded row is archived first, in this
                # same transaction, so the update cannot land without its
                # predecessor being kept.
                _archive(conn, previous, line.source_hash, observed_at)
                result.corrections_archived += 1

            values = (
                line.game_id, line.provider, line.athlete_id, team_id, opponent_id,
                line.date_utc, line.season, line.season_type,
                int(line.did_not_play), line.dnp_reason,
                None if line.starter is None else int(line.starter),
                None if line.ejected is None else int(line.ejected),
                line.minutes, line.pts, line.reb, line.ast,
                line.source, line.source_hash, observed_at, fetched_at,
                line_count,
            )
            updates = ", ".join(
                f"{c}=excluded.{c}" for c in _LINE_COLUMNS
                if c not in ("game_id", "provider", "athlete_id")
            )
            conn.execute(
                f"INSERT INTO courtgeek_player_games "
                f"({', '.join(_LINE_COLUMNS)}) "
                f"VALUES ({', '.join('?' * len(_LINE_COLUMNS))}) "
                f"ON CONFLICT(provider, athlete_id, game_id) DO UPDATE SET {updates}",
                values,
            )
            if previous is None:
                result.inserted += 1
            else:
                result.updated += 1

    return result


_ARCHIVE_COLUMNS = (
    "game_id", "provider", "athlete_id", "team_id", "opponent_team_id",
    "date_utc", "season", "season_type", "did_not_play", "dnp_reason",
    "starter", "ejected", "minutes", "pts", "reb", "ast",
    "source", "source_hash", "observed_at", "fetched_at",
)


def _archive(conn, previous, replacement_hash: str, detected_at: str) -> None:
    """Copy the superseded observation into the append-only history.

    `revision` is the next counter for this line, read inside the caller's
    transaction. A timestamp key would collide if two corrections were
    detected in the same tick; a counter cannot, and it orders the
    versions. Nothing here updates or deletes an existing history row.
    """
    revision = conn.execute(
        "SELECT COALESCE(MAX(revision), 0) + 1 FROM "
        "courtgeek_player_game_corrections "
        "WHERE provider = ? AND athlete_id = ? AND game_id = ?",
        (previous["provider"], previous["athlete_id"], previous["game_id"]),
    ).fetchone()[0]
    columns = (*_ARCHIVE_COLUMNS, "revision", "superseded_by_hash",
               "hash_version", "detected_at")
    conn.execute(
        f"INSERT INTO courtgeek_player_game_corrections "
        f"({', '.join(columns)}) "
        f"VALUES ({', '.join('?' * len(columns))})",
        (*(previous[c] for c in _ARCHIVE_COLUMNS),
         revision, replacement_hash, HASH_VERSION, detected_at),
    )


# ------------------------------------------------------------- retractions
#
# A stored row that the CURRENT observation policy would not store, and that
# re-ingestion cannot fix: ingestion upserts the lines it keeps and never
# deletes, and resume does not re-fetch a game whose rows add up. Each such
# row is named here by exact identity AND the hash it was stored under, so a
# retraction removes that observation and nothing else — if the row has
# changed since, it is refused rather than guessed at.
#
# The superseded row goes into `courtgeek_player_game_corrections` through
# `_archive`, exactly as a provider correction does: every persisted column,
# its `source_hash`, `observed_at` and `fetched_at` survive. Where a
# correction records the hash that replaced the row, a retraction records
# `retracted:<reason>` — no row replaced it, and the reason is the audit.

RETRACTED_PREFIX = "retracted:"


class RetractionError(IngestError):
    """A retraction that cannot be applied exactly as specified."""


@dataclass(frozen=True)
class Retraction:
    game_id: str
    provider: str
    athlete_id: str
    #: The hash the row was stored under. Anything else is not this row.
    source_hash: str
    #: Short code, recorded in the archive as `retracted:<reason>`.
    reason: str

    @property
    def marker(self) -> str:
        return f"{RETRACTED_PREFIX}{self.reason}"


RETRACTIONS: Tuple[Retraction, ...] = (
    # NY @ BOS, 2026-10-23. Pacome Dadiet: no `didNotPlay`, "--" minutes,
    # every other cell zero, absent from all 475 plays. Stored as a played
    # game before `participation_unconfirmed` existed; the current policy
    # records it as a coverage gap. Source evidence, verbatim:
    # backend/tests/fixtures/espn_summary_unconfirmed_401909095.json.
    Retraction(
        game_id="401909095",
        provider="espn",
        athlete_id="5211983",
        source_hash="cb69852d2a23a943e39d748413cd85dc9d83d35b548add62f881bcce386e9cac",
        reason="participation_unconfirmed",
    ),
)


def apply_retractions(
    warehouse: Warehouse,
    retractions: Tuple[Retraction, ...] = RETRACTIONS,
    *,
    detected_at: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[Retraction, str]:
    """Apply each retraction once. Idempotent; returns an outcome per entry.

    * "retracted" — archived and removed now (or would be, on `dry_run`).
    * "already_retracted" — gone, and the archive holds it under this reason.
    * "not_stored" — never stored, e.g. ingested after the policy changed.

    The game's remaining rows are re-stamped to the new line count in the
    same transaction, so the game stays complete for resume and reconciles
    on any later re-fetch. Raises `RetractionError` — writing nothing for
    that entry — if the stored row's hash differs, or if the game was not
    complete as stored.
    """
    detected_at = detected_at or _now()
    outcomes: Dict[Retraction, str] = {}
    conn = warehouse.conn
    for r in retractions:
        key = (r.provider, r.athlete_id, r.game_id)
        row = conn.execute(
            "SELECT * FROM courtgeek_player_games "
            "WHERE provider = ? AND athlete_id = ? AND game_id = ?", key,
        ).fetchone()
        if row is None:
            archived = conn.execute(
                "SELECT 1 FROM courtgeek_player_game_corrections "
                "WHERE provider = ? AND athlete_id = ? AND game_id = ? "
                "AND source_hash = ? AND superseded_by_hash = ?",
                (*key, r.source_hash, r.marker),
            ).fetchone()
            outcomes[r] = "already_retracted" if archived else "not_stored"
            continue
        if row["source_hash"] != r.source_hash:
            raise RetractionError(
                f"game {r.game_id} athlete {r.athlete_id}: stored hash "
                f"{row['source_hash']} is not the retracted {r.source_hash}"
            )
        rest, low, high = conn.execute(
            "SELECT COUNT(*), MIN(source_line_count), MAX(source_line_count) "
            "FROM courtgeek_player_games WHERE game_id = ?", (r.game_id,),
        ).fetchone()
        if not (low == high == rest):
            raise RetractionError(
                f"game {r.game_id} is not complete as stored ({rest} rows, "
                f"line counts {low}-{high}); refusing to re-stamp it"
            )
        outcomes[r] = "retracted"
        if dry_run:
            continue
        with warehouse.transaction() as tx:
            _archive(tx, row, r.marker, detected_at)
            tx.execute(
                "DELETE FROM courtgeek_player_games "
                "WHERE provider = ? AND athlete_id = ? AND game_id = ?", key,
            )
            tx.execute(
                "UPDATE courtgeek_player_games SET source_line_count = ? "
                "WHERE game_id = ?", (rest - 1, r.game_id),
            )
    return outcomes
