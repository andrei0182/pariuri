"""Rezultatele unei zile, din BetExplorer + Superbet.

- BetExplorer (sursa principala): ATP / WTA / Challenger / WTA 125 / ITF, cu
  suprafata turneului si scorul pe seturi.
- Superbet (index "finished", CONFIRMAT 2026-12-21: pastreaza meciurile
  terminate ~14 zile, cu scorul pe seturi in inplay_stats.periods): completeaza
  ce lipseste pe BetExplorer - turneele UTR si calificarile ITF, pe care
  TennisExplorer le avea. Suprafata o luam de la un turneu BetExplorer din
  acelasi oras, cand exista.

Un meci prezent in ambele surse e pastrat o singura data (BetExplorer).
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

import requests

from . import betexplorer as be
from . import events, tournaments
from .names import PlayerIndex, key, pair_keys

logger = logging.getLogger(__name__)

# tur Superbet -> tour_type din istoric; restul (dublu, juniori, demonstrative,
# simulari, competitii pe echipe) nu intra in istoric
SB_TOUR_TYPES = {
    "atp": "atp-single", "challenger": "atp-single", "itf-m": "atp-single", "utr-m": "atp-single",
    "wta": "wta-single", "wta-125": "wta-single", "itf-f": "wta-single", "utr-f": "wta-single",
}
# sufixul pus numelui de turneu ca underdog.history_level sa-i stie nivelul,
# la fel ca numele TennisExplorer ("Antalya 38 ITF", "Blumenau challenger")
_LEVEL_SUFFIX = {
    "Challenger Men - Singles": "challenger", "Challenger Women - Singles": "challenger",
    "WTA 125 - Singles": "125", "ITF Men - Singles": "ITF", "ITF Women - Singles": "ITF",
    "UTR Men - Singles": "UTR", "UTR Women - Singles": "UTR",
    "challenger": "challenger", "wta-125": "125", "itf-m": "ITF", "itf-f": "ITF", "utr-m": "UTR", "utr-f": "UTR",
}


@dataclass
class Finished:
    date: str  # ISO
    tour_type: str
    tournament: str
    tournament_slug: str
    surface: str
    match_id: str  # "be:<id>" sau "sb:<event_id>"
    home: str  # format "Nume I."
    away: str
    status: str  # "FIN" / "RET" / "WO" / "CAN"
    winner: int  # 1 = home, 2 = away, 0 = necunoscut
    sets: list[tuple[int, int]] = field(default_factory=list)  # home:away
    source: str = "be"

    @property
    def winner_name(self) -> str:
        return self.home if self.winner == 1 else self.away

    @property
    def loser_name(self) -> str:
        return self.away if self.winner == 1 else self.home

    def score(self) -> str:
        """Din perspectiva castigatorului, ex. "6-4 3-6 10-5"."""
        flip = self.winner == 2
        return " ".join(f"{b}-{a}" if flip else f"{a}-{b}" for a, b in self.sets)

    def complete(self) -> bool:
        """Terminat normal, cu toate seturile jucate (aceleasi reguli ca
        parse_results_page de la TennisExplorer: fara abandon / walkover)."""
        if self.status != "FIN" or self.winner not in (1, 2) or not self.sets:
            return False
        sets = [(a, b) if self.winner == 1 else (b, a) for a, b in self.sets]
        won = sum(a > b for a, b in sets)
        lost = sum(b > a for a, b in sets)
        if won <= lost or won < 2 or won + lost != len(sets):
            return False
        if not all(_set_finished(a, b) for a, b in sets[:-1]):
            return False
        last = sets[-1]
        # setul decisiv poate fi super tie-break: BetExplorer / TE il scriu
        # cu punctele (10-8), Superbet ca un singur game (1-0)
        return (_set_finished(*last) or (max(last) >= 10 and abs(last[0] - last[1]) >= 2)
                or (len(sets) == 3 and sorted(last) == [0, 1]))


def _set_finished(a: int, b: int) -> bool:
    high, low = max(a, b), min(a, b)
    return (high >= 6 and high - low >= 2) or (high == 7 and low >= 5)


def _from_be(m: be.BEMatch) -> Optional[Finished]:
    if m.tour_type is None:
        return None
    suffix = _LEVEL_SUFFIX.get(m.category, "")
    name = f"{m.tournament} {suffix}".strip() if suffix and suffix.lower() not in m.tournament.lower() else m.tournament
    return Finished(
        date=m.when.date().isoformat(), tour_type=m.tour_type, tournament=name,
        tournament_slug=m.tournament_slug, surface=m.surface, match_id=f"be:{m.match_id}",
        home=m.home, away=m.away, status=m.status, winner=m.winner, sets=list(m.sets), source="be",
    )


# --------------------------------------------------------------- Superbet

FINISHED_INDEX = "finished"


def _sb_tour_by_tournament() -> dict[int, tuple[str, str]]:
    """tournament_id -> (tur, slug turneu), din mapping-ul static Superbet."""
    out: dict[int, tuple[str, str]] = {}
    try:
        mapping = tournaments.tennis_tournaments()
    except requests.RequestException as exc:
        logger.warning("Superbet: mapping-ul de turnee nu s-a putut citi: %s", exc)
        return out
    for slug, value in mapping.items():
        parts = slug.split("---")
        if len(parts) < 3:
            continue
        for tid in tournaments.normalize_tournament_value(value):
            out[tid] = (parts[1], parts[2])
    return out


def fetch_superbet_finished(day: dt.date) -> list[dict]:
    """Evenimentele de tenis terminate cu data `day` (UTC) din indexul "finished"."""
    params = {
        "startDate": events._iso_utc(day), "endDate": events._iso_utc(day + dt.timedelta(days=1)),
        "index": FINISHED_INDEX, "sports": events.TENNIS_SPORT_ID,
    }
    try:
        resp = events._session.get(events.EVENTS_URL, params=params, timeout=60)
        resp.raise_for_status()
        return resp.json().get("events", [])
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Superbet finished %s: %s", day, exc)
        return []


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


_SB_STATUS = {"END": "FIN", "FIN": "FIN", "RET": "RET", "WO": "WO", "W.O.": "WO"}


def _tournament_name(slug: str) -> str:
    """"itf-m-monastir-tun-calificari" -> "Monastir Tun calificari"."""
    words = [w for w in slug.split("-") if w not in ("itf", "utr", "m", "f", "atp", "wta")]
    return " ".join(w if w == "calificari" else w.capitalize() for w in words)


def _from_superbet(event: dict, tours: dict[int, tuple[str, str]], players: PlayerIndex) -> Optional[Finished]:
    fixture = event.get("fixture") or {}
    tour, tslug = tours.get(_int(fixture.get("tournament_id")), ("", ""))
    tour_type = SB_TOUR_TYPES.get(tour)
    if tour_type is None or tslug.endswith("dublu"):
        return None
    home_full, _, away_full = str(fixture.get("event_name", "")).partition("·")
    if not away_full or "/" in home_full or "/" in away_full:
        return None
    meta = event.get("inplay_stats_metadata") or {}
    if meta.get("status") != "FINISHED":
        return None
    stats = event.get("inplay_stats") or {}
    periods = sorted(stats.get("periods") or [], key=lambda p: _int(p.get("num")))
    sets = [(_int(p.get("home_team_score")), _int(p.get("away_team_score"))) for p in periods]
    sh, sa = _int(stats.get("home_team_score")), _int(stats.get("away_team_score"))
    label = str(meta.get("event_status_label", "")).upper()
    status = _SB_STATUS.get(label, "FIN" if label in ("", "END") else label)
    name = f"{_tournament_name(tslug)} {_LEVEL_SUFFIX.get(tour, '')}".strip()
    when = str(fixture.get("utc_date") or fixture.get("event_date") or "")[:10]
    return Finished(
        date=when, tour_type=tour_type, tournament=name, tournament_slug=f"/superbet/{tour}/{tslug}/{when[:4]}/",
        surface="", match_id=f"sb:{event.get('event_id')}",
        home=players.short_from_full(home_full.strip()), away=players.short_from_full(away_full.strip()),
        status=status, winner=1 if sh > sa else (2 if sa > sh else 0), sets=sets, source="sb",
    )


# ------------------------------------------------------------------ zi

_CITY_RE = re.compile(r"[a-z]{4,}")


def _city_tokens(text: str) -> set[str]:
    stop = {"challenger", "calificari", "singles", "series", "tennis", "women", "pro", "match"}
    return {t for t in _CITY_RE.findall(key(text).partition("|")[0]) if t not in stop}


def fetch_day(day: dt.date, players: PlayerIndex, superbet: bool = True) -> list[Finished]:
    """Toate meciurile de simplu terminate in ziua `day`, ambele surse."""
    # paginile BetExplorer D si D+1 acopera zilele D-1 .. D+2; le folosim pe
    # toate la eliminarea dublurilor (Superbet e pe UTC, BetExplorer pe ora
    # locala, deci un meci de noapte poate fi pe zile vecine in cele doua surse)
    be_all = [m for m in be._fetch_days(be.RESULTS_URL, day, (0, 1)) if m.is_single]
    out = [f for f in (_from_be(m) for m in be_all if m.when.date() == day and m.status) if f is not None]
    if not superbet:
        return out
    seen = {pair_keys(m.home, m.away) for m in be_all}
    surfaces = {t: f.surface for f in out if f.surface for t in _city_tokens(f.tournament)}
    tours = _sb_tour_by_tournament()
    added = 0
    for event in fetch_superbet_finished(day):
        f = _from_superbet(event, tours, players)
        if f is None or pair_keys(f.home, f.away) in seen:
            continue
        f.surface = next((surfaces[t] for t in _city_tokens(f.tournament) if t in surfaces), "")
        seen.add(pair_keys(f.home, f.away))
        out.append(f)
        added += 1
    logger.info("%s: %d meciuri BetExplorer + %d doar pe Superbet", day, len(out) - added, added)
    return out
