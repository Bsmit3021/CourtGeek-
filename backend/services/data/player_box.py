"""ESPN player box scores, parsed into CourtGeek rows.

    from backend.services.data.player_box import parse_box_score
    parsed = parse_box_score(summary_payload)

Pure. No network, no database, no clock — everything returned is derived
from the payload handed in, so a test is a fixture and nothing else.

This is the second parser over the same bytes: `src/lib/espn.ts` already
reads `boxscore.players` to render `/games/[id]`. Two parsers that can
disagree about the same game is the failure this project calls a second
model nobody benchmarked, so the divergences are deliberate and listed:

* **Joined on `keys`, not `names`.** ESPN publishes both — `names`/`labels`
  are display headers (`PTS`, `REB`) and `keys` are semantic
  (`points`, `rebounds`). The TypeScript side renders a table and needs the
  headers; a row that is going into a column called `pts` needs the
  meaning. `keys` is also what `espn_loader._SCALAR_STATS` already matches
  on for team statistics, so this agrees with the existing ingester rather
  than inventing a third convention. Position in the array is never used.

* **Typed and nullable, not strings.** `zip()` in the TypeScript yields
  `Record<string, string>` for display. Here a missing value is `None` and
  a published zero is `0.0`, because the two mean different things in the
  warehouse and the column type cannot hold "".

* **Loud on a malformed identity.** The renderer degrades to `'Unknown'`
  and an empty id so a page still draws. Nothing here may write a row it
  cannot name, so a bad game, team or athlete id raises.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.services.forecast.history import utc

SOURCE = "espn:summary"

# Bumped when the canonical hash representation changes meaning. A row whose
# stored hash carries an older version is not comparable with a new one and
# must be re-hashed rather than assumed equal.
#
# v2: `starter` and `ejected` joined the hash. They are persisted columns, so
#     a provider correcting either is a correction this must detect; leaving
#     them out meant a re-ingest would call the row unchanged and keep the
#     stale value. No rows exist at v1 — ingestion is not written yet — so
#     nothing needs re-hashing today.
HASH_VERSION = 2

# The four statistics R0 persists, as ESPN's own `keys` entries.
_STAT_KEYS = {
    "minutes": "minutes",
    "points": "pts",
    "rebounds": "reb",
    "assists": "ast",
}

# Fallback when a payload carries display headers but no `keys`. Not observed
# in any captured fixture — every one of the six publishes `keys` — so this
# exists to degrade rather than to be relied on.
_STAT_NAMES = {"MIN": "minutes", "PTS": "pts", "REB": "reb", "AST": "ast"}

# `providerId` from src/lib/athleteIdentity.ts, verbatim: a positive integer
# with no leading zero, at most 16 digits. Same rule on both sides, so an id
# the site will not link to is an id this will not store.
_PROVIDER_ID = re.compile(r"^[1-9]\d{0,15}$")

_MMSS = re.compile(r"^(\d+):([0-5]\d)$")

# A box-score cell that records nothing happening: "0", "0-0" (made-attempted),
# "+0"/"-0" (plus-minus). Blank and "--" are absence, handled separately.
_ZERO_CELL = re.compile(r"^[+-]?0+(?:\.0+)?(?:-0+(?:\.0+)?)?$")


def _records_activity(value: Any) -> bool:
    """True when a cell shows the player did something on the floor."""
    if value is None:
        return False
    text = str(value).strip()
    return text not in ("", "--") and not _ZERO_CELL.match(text)


class BoxScoreError(ValueError):
    """A payload that cannot be turned into named rows.

    Raised only for identities and shapes that are required. A player who
    did not play, a statistic the provider omitted, and a game with no
    player coverage at all are ordinary outcomes, not errors.
    """


def provider_id(value: Any) -> Optional[str]:
    """ESPN's id as an opaque string, or None if it is not one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    if isinstance(value, (str, int, float)):
        text = str(int(value)) if isinstance(value, float) else str(value)
        return text if _PROVIDER_ID.match(text) else None
    return None


def parse_minutes(value: Any) -> Optional[float]:
    """Minutes as a float.

    Every captured fixture publishes a plain integer (`"20"`), across 2004,
    2016, 2024 and a live game. `MM:SS` is accepted because it is the other
    form ESPN uses elsewhere, but it has not been observed here.

    A present value in neither form raises: minutes is one of the four
    statistics R0 exists to report, and silently storing NULL would turn a
    provider format change into missing data nobody notices.
    """
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text == "--":
        return None
    try:
        return float(text)
    except ValueError:
        pass
    if match := _MMSS.match(text):
        return int(match.group(1)) + int(match.group(2)) / 60.0
    raise BoxScoreError(f"unrecognised minutes value {value!r}")


def _stat(value: Any) -> Optional[float]:
    """A counting statistic. `""` and absent are None; `"0"` is 0.0."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text == "--":
        return None
    try:
        return float(text)
    except ValueError:
        raise BoxScoreError(f"unrecognised statistic value {value!r}") from None


@dataclass(frozen=True)
class AthleteRecord:
    """A `courtgeek_athletes` row, less the first/last seen timestamps the
    ingester owns."""

    provider: str
    athlete_id: str
    guid: Optional[str]
    display_name: str
    short_name: Optional[str]


@dataclass(frozen=True)
class PlayerGameRecord:
    """One observed player line.

    `espn_team_id` and `espn_opponent_team_id` are **ESPN's** ids, not
    `teams.team_id`. The warehouse keys teams on its own integer and stores
    ESPN's separately (`teams.espn_id`), and resolving one to the other is a
    database read this module must not do. The ingester maps them.
    """

    game_id: str
    provider: str
    athlete_id: str
    espn_team_id: str
    espn_opponent_team_id: Optional[str]
    date_utc: str
    season: int
    season_type: int
    did_not_play: bool
    dnp_reason: Optional[str]
    starter: Optional[bool]
    ejected: Optional[bool]
    minutes: Optional[float]
    pts: Optional[float]
    reb: Optional[float]
    ast: Optional[float]
    source: str
    source_hash: str
    #: Not flagged a DNP, every published cell a zero, and either no minutes
    #: published (`--`) or "0" minutes with no play naming the player: nothing
    #: shows he took the floor.
    #: Not persisted and not hashed — such a line is never stored.
    participation_unconfirmed: bool = False

    @property
    def statistics_observed(self) -> bool:
        """True when the provider published at least one of the four.

        Three states are possible and all three are different facts:

        * `did_not_play` — the provider said the player sat.
        * not `did_not_play` and `statistics_observed` — a played line.
        * neither — the provider published the player and no statistics,
          and said nothing about why. Not a DNP, not a zero line. An
          ingester should refuse this rather than store a row asserting
          either.

        Published zeros count as statistics here, so a line can be
        `statistics_observed` and still `participation_unconfirmed`: zeros
        beside unpublished minutes do not show the player played.
        """
        return any(v is not None for v in (self.minutes, self.pts, self.reb, self.ast))


@dataclass(frozen=True)
class UnidentifiedLine:
    """A published line with no usable athlete id and no participation.

    ESPN sometimes lists a bench player with no `id`, `guid` or
    `displayName` — measured in 33 Chicago games of 2025-26, always one
    player and never with a played line. Nothing can key such a line, and
    nothing here may invent a key from a short label, so it is never stored.
    It is kept so the omission stays visible: an explicit DNP
    (`did_not_play`) or a line with nothing showing he took the floor
    (`participation_unconfirmed`). An unidentified line WITH evidence of
    participation is not one of these; the game is refused instead.
    """

    espn_team_id: str
    #: The provider's own label (`shortName`, else `displayName`), as
    #: published. Provenance for a human reader only — never an identity.
    label: Optional[str]
    reason: str


@dataclass(frozen=True)
class ParsedBoxScore:
    game_id: str
    date_utc: str
    season: int
    season_type: int
    #: ESPN's own `status.type.state` — "pre", "in" or "post".
    state: str
    #: `status.type.completed`, as published. Never inferred from the clock
    #: or from the tipoff having passed.
    completed: bool
    athletes: List[AthleteRecord] = field(default_factory=list)
    lines: List[PlayerGameRecord] = field(default_factory=list)
    #: Lines omitted because they carry no usable athlete id and no
    #: participation. Not in `lines`, so never stored or counted.
    unidentified: List[UnidentifiedLine] = field(default_factory=list)

    @property
    def has_player_coverage(self) -> bool:
        """False when ESPN published the column headers and no athletes.

        Three of the six captured fixtures are early-preseason games whose
        `boxscore.players` carries a full `names` array and an empty
        `athletes` list. That is absence of coverage, not a game in which
        nobody recorded a statistic, and a caller must not read it as zeros.
        """
        return bool(self.lines)

    @property
    def is_final(self) -> bool:
        """Eligible to be stored as a completed line."""
        return self.completed and self.state == "post"


def observation_hash(
    *,
    game_id: str,
    provider: str,
    athlete_id: str,
    espn_team_id: str,
    did_not_play: bool,
    dnp_reason: Optional[str],
    starter: Optional[bool],
    ejected: Optional[bool],
    minutes: Optional[float],
    pts: Optional[float],
    reb: Optional[float],
    ast: Optional[float],
    hash_version: int = HASH_VERSION,
) -> str:
    """SHA-256 over the canonical observation.

    Canonical form is `json.dumps(..., sort_keys=True, separators=(",", ":"))`
    of exactly the fields below, so two payloads that differ only in key
    order, whitespace, or in any field not listed hash the same.

    **Included:** what names the observation (game, provider, athlete, team)
    and everything it asserts that is persisted — the four statistics, the
    DNP state and its reason, and `starter`/`ejected`. The rule is simply
    that every column written from this observation is in the hash, because
    a column outside it is one a correction could change while the row
    still compared equal.

    **Excluded:** `fetched_at` and `observed_at`, which say when *we* looked
    and would make every re-ingest a false correction; and the athlete's
    display name, jersey and position, which are profile facts that live on
    `courtgeek_athletes` and change without the line changing.

    Statistics are normalised to floats first, so `"7"`, `7` and `7.0` are
    one observation. `None` and `0.0` hash differently, which is the point.
    """
    canonical = json.dumps(
        {
            "v": hash_version,
            "game_id": game_id,
            "provider": provider,
            "athlete_id": athlete_id,
            "team_id": espn_team_id,
            "dnp": did_not_play,
            "dnp_reason": dnp_reason,
            "starter": starter,
            "ejected": ejected,
            "minutes": minutes,
            "pts": pts,
            "reb": reb,
            "ast": ast,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _header(payload: Any) -> Tuple[str, str, int, int, str, bool, Dict[str, str]]:
    if not isinstance(payload, dict):
        raise BoxScoreError("summary payload must be an object")
    header = payload.get("header")
    if not isinstance(header, dict):
        raise BoxScoreError("summary payload has no header")

    game_id = provider_id(header.get("id"))
    if not game_id:
        raise BoxScoreError(f"invalid game id {header.get('id')!r}")

    competitions = header.get("competitions")
    if not isinstance(competitions, list) or not competitions:
        raise BoxScoreError(f"game {game_id} has no competition")
    competition = competitions[0]
    if not isinstance(competition, dict):
        raise BoxScoreError(f"game {game_id} has a malformed competition")

    raw_date = competition.get("date")
    if not isinstance(raw_date, str) or not raw_date:
        raise BoxScoreError(f"game {game_id} has no date")
    try:
        # ESPN publishes "2026-10-27T02:00Z"; normalise to the warehouse's
        # own offset-bearing form so a join on date never compares shapes.
        date_utc = utc(raw_date).isoformat()
    except ValueError as exc:
        raise BoxScoreError(f"game {game_id} has an unparseable date {raw_date!r}") from exc

    season = header.get("season")
    if not isinstance(season, dict):
        raise BoxScoreError(f"game {game_id} has no season block")
    year, season_type = season.get("year"), season.get("type")
    if not isinstance(year, int) or isinstance(year, bool):
        raise BoxScoreError(f"game {game_id} has an invalid season year {year!r}")
    if not isinstance(season_type, int) or isinstance(season_type, bool):
        raise BoxScoreError(f"game {game_id} has an invalid season type {season_type!r}")

    status = ((competition.get("status") or {}).get("type") or {})
    state = status.get("state")
    if state not in ("pre", "in", "post"):
        raise BoxScoreError(f"game {game_id} has an unknown status state {state!r}")
    # Taken as published. A game whose tipoff has passed is not thereby
    # final — a postponement and a game in its fourth quarter both look
    # "past" on the clock, and neither is a result.
    completed = status.get("completed") is True

    opponents = _opponents(competition)
    return game_id, date_utc, year, season_type, state, completed, opponents


def _opponents(competition: Dict[str, Any]) -> Dict[str, str]:
    """ESPN team id -> the other side's ESPN team id.

    Empty when the payload does not support the mapping — fewer or more than
    two valid competitors, or both sides resolving to one team. The opponent
    is then recorded as unknown rather than guessed.
    """
    ids: List[str] = []
    for competitor in competition.get("competitors") or []:
        if not isinstance(competitor, dict):
            return {}
        team_id = provider_id((competitor.get("team") or {}).get("id")) or provider_id(
            competitor.get("id")
        )
        if not team_id:
            return {}
        ids.append(team_id)
    if len(ids) != 2 or ids[0] == ids[1]:
        return {}
    return {ids[0]: ids[1], ids[1]: ids[0]}


def _columns(statistics: Dict[str, Any]) -> Dict[int, str]:
    """Position -> our column name, resolved through ESPN's own key list."""
    keys = statistics.get("keys")
    if isinstance(keys, list) and keys:
        return {i: _STAT_KEYS[k] for i, k in enumerate(keys) if k in _STAT_KEYS}
    names = statistics.get("names") or statistics.get("labels")
    if isinstance(names, list) and names:
        return {i: _STAT_NAMES[n] for i, n in enumerate(names) if n in _STAT_NAMES}
    return {}


def parse_box_score(payload: Any, *, source: str = SOURCE) -> ParsedBoxScore:
    """Turn one ESPN summary into athlete and player-game records.

    Raises `BoxScoreError` for a payload whose game, team or athlete cannot
    be named, or for a duplicated athlete within a game. Returns a result
    with no lines — `has_player_coverage` False — when ESPN published no
    athletes for the game, which is a real and recorded ESPN behaviour.
    """
    game_id, date_utc, season, season_type, state, completed, opponents = _header(payload)

    boxscore = payload.get("boxscore")
    if boxscore is not None and not isinstance(boxscore, dict):
        raise BoxScoreError(f"game {game_id} has a malformed boxscore")
    blocks = (boxscore or {}).get("players")
    if blocks is None:
        blocks = []
    if not isinstance(blocks, list):
        raise BoxScoreError(f"game {game_id} has a malformed boxscore.players")

    athletes: List[AthleteRecord] = []
    lines: List[PlayerGameRecord] = []
    unidentified: List[UnidentifiedLine] = []
    seen: set[Tuple[str, str]] = set()
    on_court = _play_participants(payload)

    for block in blocks:
        if not isinstance(block, dict):
            raise BoxScoreError(f"game {game_id} has a malformed team block")
        team_id = provider_id((block.get("team") or {}).get("id"))
        if not team_id:
            raise BoxScoreError(
                f"game {game_id} has a team block with an invalid id "
                f"{(block.get('team') or {}).get('id')!r}"
            )
        for statistics in block.get("statistics") or []:
            if not isinstance(statistics, dict):
                raise BoxScoreError(f"game {game_id} has a malformed statistics block")
            columns = _columns(statistics)
            for entry in statistics.get("athletes") or []:
                if not isinstance(entry, dict):
                    raise BoxScoreError(f"game {game_id} has a malformed athlete entry")
                athlete = entry.get("athlete")
                if isinstance(athlete, dict) and not provider_id(athlete.get("id")):
                    unidentified.append(_unidentified(
                        entry, athlete, columns=columns, game_id=game_id, team_id=team_id,
                    ))
                    continue
                record, line = _athlete(
                    entry,
                    columns=columns,
                    game_id=game_id,
                    team_id=team_id,
                    opponent_id=opponents.get(team_id),
                    date_utc=date_utc,
                    season=season,
                    season_type=season_type,
                    source=source,
                    on_court=on_court,
                )
                key = (line.provider, line.athlete_id)
                if key in seen:
                    raise BoxScoreError(
                        f"game {game_id} lists athlete {line.athlete_id} twice"
                    )
                seen.add(key)
                athletes.append(record)
                lines.append(line)

    return ParsedBoxScore(
        game_id=game_id,
        date_utc=date_utc,
        season=season,
        season_type=season_type,
        state=state,
        completed=completed,
        athletes=athletes,
        lines=lines,
        unidentified=unidentified,
    )


def _play_participants(payload: Dict[str, Any]) -> Set[str]:
    """Athlete ids named by any play. Empty when ESPN published no plays."""
    found: Set[str] = set()
    plays = payload.get("plays")
    for play in plays if isinstance(plays, list) else []:
        for person in (play.get("participants") or []) if isinstance(play, dict) else []:
            athlete = person.get("athlete") if isinstance(person, dict) else None
            athlete_id = provider_id(athlete.get("id")) if isinstance(athlete, dict) else None
            if athlete_id:
                found.add(athlete_id)
    return found


def _unidentified(
    entry: Dict[str, Any],
    athlete: Dict[str, Any],
    *,
    columns: Dict[int, str],
    game_id: str,
    team_id: str,
) -> UnidentifiedLine:
    """Omit a line with no usable id, or refuse the game if he played.

    Judged by exactly the evidence `_athlete` uses for a named player. A
    DNP or an unconfirmed line asserts nothing that needs an identity, so
    dropping it loses no statistic. Anything else — numeric minutes
    (including the "0" of a sub-minute appearance) or a non-zero cell —
    is a played line nobody can attribute, and discarding it would
    silently remove a real performance from the box score.
    """
    who = f"an athlete with an invalid id {athlete.get('id')!r}"
    did_not_play, _stats, _values, unconfirmed = _evidence(
        entry, columns=columns, game_id=game_id, who=who)
    if not (did_not_play or unconfirmed):
        raise BoxScoreError(
            f"game {game_id} has {who} and evidence of participation"
        )
    label = next(
        (athlete[k].strip() for k in ("shortName", "displayName")
         if isinstance(athlete.get(k), str) and athlete[k].strip()),
        None,
    )
    return UnidentifiedLine(
        espn_team_id=team_id,
        label=label,
        reason="did_not_play" if did_not_play else "participation_unconfirmed",
    )


def _athlete(
    entry: Dict[str, Any],
    *,
    columns: Dict[int, str],
    game_id: str,
    team_id: str,
    opponent_id: Optional[str],
    date_utc: str,
    season: int,
    season_type: int,
    source: str,
    on_court: Set[str],
) -> Tuple[AthleteRecord, PlayerGameRecord]:
    athlete = entry.get("athlete")
    if not isinstance(athlete, dict):
        raise BoxScoreError(f"game {game_id} has an athlete entry with no athlete")
    athlete_id = provider_id(athlete.get("id"))
    if not athlete_id:
        raise BoxScoreError(
            f"game {game_id} has an athlete with an invalid id {athlete.get('id')!r}"
        )
    display_name = athlete.get("displayName")
    if not isinstance(display_name, str) or not display_name.strip():
        raise BoxScoreError(f"game {game_id} athlete {athlete_id} has no display name")

    did_not_play, stats, values, participation_unconfirmed = _evidence(
        entry, columns=columns, game_id=game_id, who=f"athlete {athlete_id}",
        named_in_plays=athlete_id in on_court)

    reason = entry.get("reason")
    record = AthleteRecord(
        provider="espn",
        athlete_id=athlete_id,
        guid=athlete.get("guid") if isinstance(athlete.get("guid"), str) else None,
        display_name=display_name.strip(),
        short_name=athlete.get("shortName") if isinstance(athlete.get("shortName"), str) else None,
    )
    line = PlayerGameRecord(
        game_id=game_id,
        provider="espn",
        athlete_id=athlete_id,
        espn_team_id=team_id,
        espn_opponent_team_id=opponent_id,
        date_utc=date_utc,
        season=season,
        season_type=season_type,
        did_not_play=did_not_play,
        dnp_reason=(
            reason.strip()
            if did_not_play and isinstance(reason, str) and reason.strip()
            else None
        ),
        starter=bool(entry["starter"]) if "starter" in entry else None,
        ejected=bool(entry["ejected"]) if "ejected" in entry else None,
        minutes=stats["minutes"],
        pts=stats["pts"],
        reb=stats["reb"],
        ast=stats["ast"],
        source=source,
        source_hash="",
        participation_unconfirmed=participation_unconfirmed,
    )
    return record, _with_hash(line)


def _evidence(
    entry: Dict[str, Any],
    *,
    columns: Dict[int, str],
    game_id: str,
    who: str,
    named_in_plays: Optional[bool] = None,
) -> Tuple[bool, Dict[str, Optional[float]], List[Any], bool]:
    """(did_not_play, stats, raw values, participation_unconfirmed).

    The participation rules, shared by named and unidentified lines so the
    two can never disagree about whether a player took the floor.
    """
    raw = entry.get("stats")
    if raw is not None and not isinstance(raw, list):
        raise BoxScoreError(f"game {game_id} {who} has malformed stats")
    values = raw or []

    # A DNP is asserted only on `didNotPlay`, and only when it is literally
    # true. Across the six fixtures that flag is exactly right: all 32
    # empty-stats rows carry it, and no row with statistics does.
    #
    # **An empty `stats` array is deliberately NOT evidence.** At row level
    # it is indistinguishable from a game ESPN published without player
    # coverage — three of the six fixtures are such games — so treating it
    # as a DNP would assert that a named player sat out when the provider
    # never said so. A row like that parses as not-a-DNP with every
    # statistic None, which `statistics_observed` reports and an ingester
    # can refuse.
    #
    # **`active` is not evidence**, despite the name. Measured across the
    # fixtures, `active: false` appears on 85 players who plainly played —
    # 28 minutes and 13 points in one case — and on no row does it appear
    # without `didNotPlay` also being set. Whatever it describes, it is not
    # participation in this game.
    #
    # **`reason` is not evidence** either: ESPN sends "COACH'S DECISION" on
    # players who played, so it is meaningful only once a DNP is already
    # established, and is recorded only then.
    did_not_play = entry.get("didNotPlay") is True

    # Flagged as a DNP and carrying values is the provider contradicting
    # itself. Dropping the values here would hide it — the record would
    # reach the warehouse as an ordinary DNP and nothing downstream could
    # tell. Neither reading can be preferred, so the game is refused.
    if did_not_play and any(
        v is not None and str(v).strip() not in ("", "--") for v in values
    ):
        raise BoxScoreError(
            f"game {game_id} {who}: contradictory participation "
            f"evidence — didNotPlay with stats {values!r}"
        )

    stats: Dict[str, Optional[float]] = {"minutes": None, "pts": None, "reb": None, "ast": None}
    if not did_not_play:
        for index, column in columns.items():
            if index >= len(values):
                continue
            value = values[index]
            stats[column] = (
                parse_minutes(value) if column == "minutes" else _stat(value)
            )

    # Zeros are not participation on their own. Measured over all 2,903
    # lines of the first 107 games of 2026-27: ESPN publishes "0" minutes
    # for players who entered briefly (9 lines, every one of them present in
    # the play-by-play) and "--" exactly once — 401909095, an unflagged
    # player with every other cell zero who appears in none of its 475
    # plays. Published zeros beside "--" minutes are therefore no evidence
    # that the player took the floor, and nor is the absence of `didNotPlay`
    # evidence that he sat (`active` and `reason` remain uninformative, as
    # above). The line is unconfirmed: neither a DNP nor a played game. A
    # non-zero cell in ANY column — a foul, an attempt, a plus-minus —
    # confirms participation even when minutes are missing.
    #
    # "0" minutes with every cell zero is a sub-minute appearance only if the
    # play-by-play names the player. Measured on all 227 stored zero-minute
    # lines of 2024-25 to 2026-27: every one has a non-zero cell or is named by
    # a play. Absent from the plays, or with no plays to read, it is unconfirmed.
    # `named_in_plays` is None for an unidentified line: no id to look for.
    silent = not any(_records_activity(v) for v in values)
    participation_unconfirmed = not did_not_play and silent and (
        stats["minutes"] is None
        or (stats["minutes"] == 0 and named_in_plays is False)
    )

    return did_not_play, stats, values, participation_unconfirmed


def _with_hash(line: PlayerGameRecord) -> PlayerGameRecord:
    return replace(
        line,
        source_hash=observation_hash(
            game_id=line.game_id,
            provider=line.provider,
            athlete_id=line.athlete_id,
            espn_team_id=line.espn_team_id,
            did_not_play=line.did_not_play,
            dnp_reason=line.dnp_reason,
            starter=line.starter,
            ejected=line.ejected,
            minutes=line.minutes,
            pts=line.pts,
            reb=line.reb,
            ast=line.ast,
        ),
    )
