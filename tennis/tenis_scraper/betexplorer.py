"""BetExplorer (tenis) - inlocuitorul TennisExplorer.

TennisExplorer s-a inchis in decembrie 2026: CONFIRMAT 2026-12-21, orice URL
(/matches/, /results/, /player/..., /match-detail/...) intoarce 301 catre
flashscore.com, iar rularile din 16.12 incolo gaseau "0 meciuri" fara eroare.

BetExplorer (aceeasi familie de date) are in continuare pagini server-rendered:
- /tennis/results/?year=Y&month=M&day=D - meciurile terminate. CONFIRMAT
  2026-12-21: pagina zilei D contine meciuri din D-1, D si D+1 (data-dt in ora
  locala a paginii), deci filtram dupa data si unim paginile vecine.
- /tennis/next/?year=Y&month=M&day=D - programul, cu cota MEDIE a pietei pe
  data-odd (inlocuieste "Cotă medie piață (TennisExplorer)").

Structura (CONFIRMATA pe pagini reale, vezi tests/fixtures/be_*.html):
- un <tbody> per turneu, cu <tr class="js-tournament"> si antetul
  "Challenger Men - Singles: Blumenau, clay" (categorie: turneu, suprafata);
- un <tr data-dt="zi,luna,an,ora,min"> per meci; numele jucatorilor in
  format "Nume I." (acelasi format ca TennisExplorer), castigatorul in <strong>;
- td.table-main__result: seturi castigate "2:1", sau "1:1 RET." / "WO." /
  "CAN." (abandon / walkover / anulat);
- td.table-main__partial: "(6:4, 3:6, 7:6<sup>5</sup>)" - game-uri pe set,
  in ordinea gazda:oaspete, cu tie-break-ul in <sup>.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import time
from dataclasses import dataclass, field
from html import unescape
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

BASE_URL = "https://www.betexplorer.com"
RESULTS_URL = BASE_URL + "/tennis/results/?year={y}&month={m}&day={d}"
NEXT_URL = BASE_URL + "/tennis/next/?year={y}&month={m}&day={d}"

# pauza intre cereri si reincercari cu asteptare tot mai lunga - acelasi tipar
# ca la fotbal (repo-ul live), unde BetExplorer a raspuns cu 429 la cereri dese
MIN_GAP = 3.0
RETRY_WAITS = (15, 45, 90)

_session = requests.Session()
_session.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
})
_session.mount("https://", HTTPAdapter(max_retries=Retry(total=2, backoff_factor=1.0,
                                                         status_forcelist=[500, 502, 503, 504])))
_last_request = 0.0

# categorie BetExplorer -> tour_type din data/results.csv.gz
TOUR_TYPES = {
    "ATP - Singles": "atp-single",
    "Challenger Men - Singles": "atp-single",
    "ITF Men - Singles": "atp-single",
    "UTR Men - Singles": "atp-single",
    "WTA - Singles": "wta-single",
    "WTA 125 - Singles": "wta-single",
    "Challenger Women - Singles": "wta-single",
    "ITF Women - Singles": "wta-single",
    "UTR Women - Singles": "wta-single",
}
SURFACES = {"hard": "Hard", "clay": "Clay", "grass": "Grass", "indoors": "Indoors", "carpet": "Carpet"}


@dataclass
class BEMatch:
    match_id: str  # id-ul BetExplorer, ex. "EeTjaloB"
    when: dt.datetime  # ora locala a paginii
    category: str  # ex. "Challenger Men - Singles"
    tournament: str  # ex. "Blumenau"
    tournament_path: str  # ex. "/tennis/challenger-men-singles/blumenau/"
    surface: str  # "Hard" / "Clay" / ... / ""
    home: str  # "Nume I."
    away: str
    status: str = ""  # "" = programat; "FIN" = terminat normal; "RET" / "WO" / "CAN"
    winner: int = 0  # 1 = home, 2 = away, 0 = necunoscut / neterminat
    sets: list[tuple[int, int]] = field(default_factory=list)  # game-uri pe set, home:away
    odds_home: Optional[float] = None  # cota medie a pietei
    odds_away: Optional[float] = None

    @property
    def tour_type(self) -> Optional[str]:
        return TOUR_TYPES.get(self.category)

    @property
    def is_single(self) -> bool:
        return "/" not in self.home and "/" not in self.away

    @property
    def tournament_slug(self) -> str:
        """Cheia turneului in data/results.csv.gz si tournament_surfaces.csv,
        cu anul inclus ca la TennisExplorer (o editie = un slug)."""
        return f"{self.tournament_path}{self.when.year}/"

    def score_text(self, winner_first: bool = True) -> str:
        """Scor pe seturi, ex. "6-4 3-6 10-5"; implicit din perspectiva castigatorului."""
        flip = winner_first and self.winner == 2
        return " ".join(f"{b}-{a}" if flip else f"{a}-{b}" for a, b in self.sets)


def _get(url: str, timeout: float = 30.0) -> Optional[str]:
    global _last_request
    for attempt, wait in enumerate((0,) + RETRY_WAITS):
        if wait:
            logger.info("BetExplorer a refuzat (%s), reincerc in %ss", url, wait)
            time.sleep(wait)
        gap = MIN_GAP - (time.monotonic() - _last_request)
        if gap > 0:
            time.sleep(gap)
        _last_request = time.monotonic()
        try:
            resp = _session.get(url, timeout=timeout)
        except requests.RequestException as exc:
            logger.warning("BetExplorer: cerere esuata %s: %s", url, exc)
            continue
        if resp.status_code == 200:
            return resp.text
        if resp.status_code not in (403, 429):
            logger.warning("BetExplorer: %s -> HTTP %s", url, resp.status_code)
            return None
    return None


_TBODY_RE = re.compile(r"<tbody[^>]*>(.*?)</tbody>", re.S)
_HEAD_RE = re.compile(r'<a href="(/tennis/[^"]+)" class="table-main__tournament[^"]*">(.*?)</a>', re.S)
_ROW_RE = re.compile(r'<tr([^>]*\bdata-dt="[^"]*"[^>]*)>(.*?)</tr>', re.S)
_DT_RE = re.compile(r'data-dt="(\d+),(\d+),(\d+),(\d+),(\d+)"')
_LINK_RE = re.compile(r'<a href="(/tennis/[^"]+/([A-Za-z0-9]{6,12})/)" class="table-main__teamsLink')
_HOME_RE = re.compile(r'table-main__teamLine--home">(.*?)</span>(?=<span|</a>)', re.S)
_AWAY_RE = re.compile(r'table-main__teamLine--away">(.*?)</span>(?=</a>)', re.S)
_RESULT_RE = re.compile(r'class="table-main__result">(.*?)</td>', re.S)
_PARTIAL_RE = re.compile(r'class="table-main__partial"[^>]*>(.*?)</td>', re.S)
_ODD_RE = re.compile(r'data-odd="([\d.]+)"')
_SUP_RE = re.compile(r"<sup>.*?</sup>", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_SET_RE = re.compile(r"(\d+)\s*:\s*(\d+)")


def _text(html: str) -> str:
    return " ".join(unescape(_TAG_RE.sub(" ", html)).split())


def _parse_head(label: str) -> tuple[str, str, str]:
    """"Challenger Men - Singles: Blumenau, clay" -> (categorie, turneu, suprafata)."""
    category, _, rest = label.partition(":")
    name, _, surface = rest.rpartition(",")
    if not name:  # fara suprafata in antet
        name, surface = rest, ""
    surface = SURFACES.get(surface.strip().lower(), "")
    if not surface:
        name = rest
    return category.strip(), name.strip(), surface


def _parse_row(attrs: str, body: str, head: tuple[str, str, str, str]) -> Optional[BEMatch]:
    m_dt, m_link = _DT_RE.search(attrs), _LINK_RE.search(body)
    m_home, m_away = _HOME_RE.search(body), _AWAY_RE.search(body)
    if not (m_dt and m_link and m_home and m_away):
        return None
    d, mo, y, hh, mm = (int(g) for g in m_dt.groups())
    path, category, tournament, surface = head
    match = BEMatch(
        match_id=m_link.group(2), when=dt.datetime(y, mo, d, hh, mm), category=category,
        tournament=tournament, tournament_path=path, surface=surface,
        home=_text(m_home.group(1)), away=_text(m_away.group(1)),
    )
    if "<strong>" in m_home.group(1):
        match.winner = 1
    elif "<strong>" in m_away.group(1):
        match.winner = 2

    m_res = _RESULT_RE.search(body)
    result = _text(m_res.group(1)).upper() if m_res else ""
    if "RET" in result:
        match.status = "RET"
    elif "WO" in result:
        match.status = "WO"
    elif "CAN" in result or "POSTP" in result or "ABN" in result:
        match.status = "CAN"
    elif _SET_RE.fullmatch(result.replace(" ", "")):
        match.status = "FIN"

    m_part = _PARTIAL_RE.search(body)
    if m_part:
        match.sets = [(int(a), int(b)) for a, b in _SET_RE.findall(_text(_SUP_RE.sub("", m_part.group(1))))]

    odds = _ODD_RE.findall(body)
    if len(odds) >= 2:
        match.odds_home, match.odds_away = float(odds[0]), float(odds[1])
    return match


def parse_page(html: str) -> list[BEMatch]:
    """Toate meciurile de pe o pagina /tennis/results/ sau /tennis/next/."""
    out: list[BEMatch] = []
    for tbody in _TBODY_RE.findall(html):
        m_head = _HEAD_RE.search(tbody)
        if not m_head:
            continue
        category, tournament, surface = _parse_head(_text(m_head.group(2)))
        head = (m_head.group(1), category, tournament, surface)
        for attrs, body in _ROW_RE.findall(tbody):
            match = _parse_row(attrs, body, head)
            if match is not None:
                out.append(match)
    return out


def _fetch_days(url_tpl: str, day: dt.date, pages: tuple[int, ...]) -> list[BEMatch]:
    seen: dict[str, BEMatch] = {}
    for offset in pages:
        d = day + dt.timedelta(days=offset)
        html = _get(url_tpl.format(y=d.year, m=d.month, d=d.day))
        if html is None:
            continue
        for match in parse_page(html):
            seen.setdefault(match.match_id, match)
    return list(seen.values())


def fetch_results(day: dt.date) -> list[BEMatch]:
    """Meciurile de SIMPLU terminate (inclusiv abandon/walkover, cu `status`)
    cu data `day`. Pagina zilei D are si D-1 / D+1, asa ca unim paginile D si
    D+1 ca sa prindem tot."""
    matches = _fetch_days(RESULTS_URL, day, (0, 1))
    return [m for m in matches if m.when.date() == day and m.is_single and m.status]


def fetch_schedule(day: dt.date) -> list[BEMatch]:
    """Programul de simplu pentru `day` si `day`+1 (meciurile Superbet de
    noapte pot cadea pe ziua urmatoare in ora locala), cu cotele medii."""
    matches = _fetch_days(NEXT_URL, day, (0, 1))
    return [m for m in matches if m.is_single and day <= m.when.date() <= day + dt.timedelta(days=1)]
