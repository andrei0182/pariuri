"""Datele unui meci (forma, H2H, recordul pe suprafete), calculate din istoricul
nostru (data/results.csv.gz) - inlocuieste pagina match-detail a TennisExplorer.

Intoarce aceleasi obiecte (MatchDetailData, RecentMatch, H2HMatch) pe care le
dadea tennisexplorer.parse_match_detail, ca restul lui main.py sa ramana
neschimbat. Diferente fata de TennisExplorer:
- clasamentul (rank) nu mai exista - main.py foloseste in locul lui
  probabilitatea Elo (elo.py), calculata din acelasi istoric;
- recordul pe suprafete e pe ultimele 12 luni (TE il dadea pe sezonul curent,
  care in ianuarie ar fi aproape gol);
- forma = ultimele 10 meciuri din istoric (TE afisa tot ultimele ~10).
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

import pandas as pd

from .tennisexplorer import H2HMatch, MatchDetailData, PlayerProfile, RecentMatch

RECENT_LIMIT = 10
SURFACE_WINDOW_DAYS = 365


@dataclass
class _Played:
    date: dt.date
    tournament: str
    surface: str
    opponent_slug: str
    opponent: str
    won: bool
    sets: list[tuple[int, int]]  # din perspectiva jucatorului


@dataclass
class LocalHistory:
    by_player: dict[str, list[_Played]] = field(default_factory=lambda: defaultdict(list))
    names: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_matches(cls, matches: pd.DataFrame) -> "LocalHistory":
        """`matches`: istoricul cu coloana `surface` (elo.load_matches())."""
        h = cls()
        for r in matches.itertuples(index=False):
            try:
                sets = [tuple(map(int, s.split("-"))) for s in str(r.score).split()]
                day = dt.date.fromisoformat(str(r.date))
            except ValueError:
                continue
            surface = r.surface if isinstance(r.surface, str) else ""
            h.by_player[r.winner_slug].append(_Played(day, r.tournament, surface, r.loser_slug, r.loser_name, True, sets))
            h.by_player[r.loser_slug].append(
                _Played(day, r.tournament, surface, r.winner_slug, r.winner_name, False, [(b, a) for a, b in sets]))
            h.names[r.winner_slug], h.names[r.loser_slug] = r.winner_name, r.loser_name
        for games in h.by_player.values():
            games.sort(key=lambda p: p.date, reverse=True)
        return h

    def _before(self, slug: str, day: dt.date) -> list[_Played]:
        return [p for p in self.by_player.get(slug, []) if p.date < day]

    def recent(self, slug: str, day: dt.date, limit: int = RECENT_LIMIT) -> list[RecentMatch]:
        return [
            RecentMatch(
                tournament=p.tournament, round="", date=p.date.strftime("%d.%m.%Y"), opponent=p.opponent,
                score=f"{sum(a > b for a, b in p.sets)}:{sum(b > a for a, b in p.sets)}", won=p.won,
            )
            for p in self._before(slug, day)[:limit]
        ]

    def surface_balance(self, slug1: str, slug2: str, day: dt.date) -> dict[str, tuple[str, str]]:
        start = day - dt.timedelta(days=SURFACE_WINDOW_DAYS)
        records: dict[str, list[list[int]]] = defaultdict(lambda: [[0, 0], [0, 0]])
        for idx, slug in enumerate((slug1, slug2)):
            for p in self._before(slug, day):
                if p.date < start:
                    break
                if p.surface:
                    records[p.surface][idx][0 if p.won else 1] += 1
        return {s: (f"{a[0]}/{a[1]}", f"{b[0]}/{b[1]}") for s, (a, b) in sorted(records.items())}

    def h2h(self, slug1: str, slug2: str, day: dt.date) -> list[H2HMatch]:
        out = []
        for p in self._before(slug1, day):
            if p.opponent_slug != slug2:
                continue
            me, other = self.names.get(slug1, ""), p.opponent
            out.append(H2HMatch(
                year=p.date.year, tournament=p.tournament, surface=p.surface,
                winner=me if p.won else other, loser=other if p.won else me,
                sets=p.sets if p.won else [(b, a) for a, b in p.sets],
            ))
        return out

    def recent_surface(self, slug1: str, slug2: str, day: dt.date, days: int = 7) -> str:
        """Suprafata ultimului meci (din ultimele `days` zile) al unuia dintre
        jucatori - de obicei joaca in acelasi turneu de la inceputul saptamanii.
        Folosita cand meciul nu e in programul BetExplorer."""
        latest = None
        for slug in (slug1, slug2):
            for p in self._before(slug, day):
                if p.date < day - dt.timedelta(days=days):
                    break
                if p.surface:
                    if latest is None or p.date > latest.date:
                        latest = p
                    break
        return latest.surface if latest else ""

    def detail(self, slug1: str, name1: str, slug2: str, name2: str, surface: str, day: dt.date) -> MatchDetailData:
        h2h = self.h2h(slug1, slug2, day)
        surface = surface or self.recent_surface(slug1, slug2, day)
        return MatchDetailData(
            player1=PlayerProfile(name=name1, slug=slug1),
            player2=PlayerProfile(name=name2, slug=slug2),
            surface_balance=self.surface_balance(slug1, slug2, day),
            player1_recent=self.recent(slug1, day),
            player2_recent=self.recent(slug2, day),
            h2h_exists=bool(h2h),
            h2h_matches=h2h,
            surface=surface,
        )
