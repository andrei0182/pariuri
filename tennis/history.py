"""Istoricul de rezultate pentru ratingul Elo si modelele de jucator.

Fisiere (comise in repo, actualizate incremental):
- data/results.csv.gz         - un rand per meci (comprimat, pandas il citeste direct)
- data/tournament_surfaces.csv - slug turneu -> suprafata
- data/market_odds.csv        - cotele medii BetExplorer salvate dimineata de
                                main.py (paginile de rezultate nu au cote)

Surse:
- pana pe 14.12.2026: TennisExplorer (/results/, vezi parse_results_page,
  pastrat pentru testele pe paginile vechi). TennisExplorer s-a inchis in
  decembrie 2026 (orice URL face redirect spre flashscore.com).
- din 15.12.2026: BetExplorer + Superbet (tenis_scraper/results.py). Jucatorii
  sunt legati de slug-urile vechi dupa nume (tenis_scraper/names.py); un
  jucator nou primeste un slug "/player/x-...".

Rulare:
    python history.py --days 10      # completeaza zilele care lipsesc
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

from tenis_scraper import names
from tenis_scraper import results as sources
from tenis_scraper import tennisexplorer as te

logger = logging.getLogger(__name__)

DATA_DIR = Path("data")
RESULTS_CSV = DATA_DIR / "results.csv.gz"
SURFACES_CSV = DATA_DIR / "tournament_surfaces.csv"
ODDS_CSV = DATA_DIR / "market_odds.csv"
# ultima zi luata de pe TennisExplorer; zilele de dupa vin din surse noi
TE_LAST_DAY = "2026-12-14"
# zilele cele mai recente se re-descarca la fiecare rulare (rezultatele de
# noapte apar tarziu); cele mai vechi, odata salvate, raman
REFRESH_DAYS = 2
RESULTS_URL = te.BASE_URL + "/results/"
TOUR_TYPES = ("atp-single", "wta-single")
SURFACES = ("hard", "clay", "grass", "indoors", "carpet")


@dataclass
class HistoricMatch:
    date: str  # ISO
    tour_type: str
    tournament: str
    tournament_slug: str  # ex. "/chengdu/2026/atp-men/"
    match_id: int
    winner_slug: str  # ex. "/player/brooksby/" - identificator unic de jucator
    loser_slug: str
    winner_name: str
    loser_name: str
    score: str  # din perspectiva castigatorului, ex. "7-5 7-5"
    odds_winner: float | None
    odds_loser: float | None


def _cell_games(cell) -> int | None:
    text = "".join(t for t in cell.find_all(string=True, recursive=False)).strip()
    return int(text) if text.isdigit() else None


def _set_finished(a: int, b: int) -> bool:
    high, low = max(a, b), min(a, b)
    return (high >= 6 and high - low >= 2) or (high == 7 and low >= 5)


def _player(row) -> tuple[str, str] | None:
    cell = row.find("td", class_="t-name")
    link = cell.find("a", href=re.compile(r"^/player/")) if cell else None
    if link is None or "/" in link.get_text():
        return None
    return link["href"], link.get_text(strip=True)


def parse_results_page(html: str, date: dt.date, tour_type: str) -> list[HistoricMatch]:
    """Meciurile de simplu terminate normal (fara walkover/abandon)."""
    soup = BeautifulSoup(html, "lxml")
    matches: list[HistoricMatch] = []
    for table in soup.find_all("table", class_="result"):
        tournament, slug = "", ""
        for tr in table.find_all("tr"):
            if "head" in (tr.get("class") or []):
                link = tr.find("a", href=True)
                if link is not None:
                    tournament, slug = link.get_text(strip=True), link["href"]
                continue
            row_id = tr.get("id") or ""
            if not re.fullmatch(r"r\d+", row_id):
                continue
            second = table.find("tr", id=row_id + "b")
            detail_link = tr.find("a", href=re.compile(r"/match-detail/"))
            if second is None or detail_link is None:
                continue
            p1, p2 = _player(tr), _player(second)
            if p1 is None or p2 is None:
                continue
            try:
                sets1 = int(tr.find("td", class_="result").get_text(strip=True))
                sets2 = int(second.find("td", class_="result").get_text(strip=True))
            except (AttributeError, ValueError):
                continue
            games1 = [_cell_games(c) for c in tr.find_all("td", class_="score")]
            games2 = [_cell_games(c) for c in second.find_all("td", class_="score")]
            sets = [(a, b) for a, b in zip(games1, games2) if a is not None and b is not None]
            if sets1 <= sets2 or sets1 < 2 or len(sets) != sets1 + sets2:
                continue  # walkover, abandon sau scor incomplet
            if not all(_set_finished(a, b) for a, b in sets[:-1]):
                continue
            last = sets[-1]
            # setul decisiv poate fi super tiebreak (ex. 10-8) - acceptat daca e castigat la 2 diferenta
            if not (_set_finished(*last) or (max(last) >= 10 and abs(last[0] - last[1]) >= 2)):
                continue
            odds = [c.get_text(strip=True) for c in tr.find_all("td", class_=["course", "coursew"])]
            odds_f = [float(o) for o in odds if re.fullmatch(r"\d+\.\d+", o)]
            match_id = te.find_match_id_from_gamedetail_link(detail_link["href"])
            if match_id is None:
                continue
            matches.append(HistoricMatch(
                date=date.isoformat(), tour_type=tour_type, tournament=tournament, tournament_slug=slug,
                match_id=match_id, winner_slug=p1[0], loser_slug=p2[0], winner_name=p1[1], loser_name=p2[1],
                score=" ".join(f"{a}-{b}" for a, b in sets),
                odds_winner=odds_f[0] if len(odds_f) == 2 else None,
                odds_loser=odds_f[1] if len(odds_f) == 2 else None,
            ))
    return matches


def parse_tournament_surface(html: str) -> str:
    """Din "(1,210,115 $, hard, men)" -> "Hard". "" daca nu apare."""
    soup = BeautifulSoup(html, "lxml")
    for box in soup.select("div.box.boxBasic.lGray"):
        m = re.search(r"\(([^)]*)\)", box.get_text(" ", strip=True))
        if not m:
            continue
        for part in m.group(1).split(","):
            if part.strip().lower() in SURFACES:
                return part.strip().capitalize()
    return ""


def load_results() -> pd.DataFrame:
    if RESULTS_CSV.exists():
        return pd.read_csv(RESULTS_CSV, dtype={"match_id": str})
    return pd.DataFrame(columns=list(HistoricMatch.__dataclass_fields__))


def load_surfaces() -> dict[str, str]:
    if SURFACES_CSV.exists():
        df = pd.read_csv(SURFACES_CSV, keep_default_na=False)
        return dict(zip(df["tournament_slug"], df["surface"]))
    return {}


def _save(results: pd.DataFrame, new_rows: list[dict]) -> pd.DataFrame:
    results = pd.concat([results, pd.DataFrame(new_rows)], ignore_index=True)
    results["match_id"] = results["match_id"].astype(str)
    results = results.drop_duplicates(subset=["match_id"], keep="last").sort_values(["date", "match_id"])
    results.to_csv(RESULTS_CSV, index=False)
    return results


def load_odds() -> dict[str, tuple[float, float, str, str]]:
    """match_id ("be:...") -> (cota home, cota away, home, away)."""
    if not ODDS_CSV.exists():
        return {}
    df = pd.read_csv(ODDS_CSV, dtype={"match_id": str})
    return {r.match_id: (r.odds_home, r.odds_away, r.home, r.away) for r in df.itertuples(index=False)}


def save_market_odds(rows: list[dict], keep_days: int = 30) -> None:
    """Adauga cotele medii din programul zilei (apelat din main.py)."""
    if not rows:
        return
    DATA_DIR.mkdir(exist_ok=True)
    new = pd.DataFrame(rows)
    if ODDS_CSV.exists():
        new = pd.concat([pd.read_csv(ODDS_CSV, dtype={"match_id": str}), new], ignore_index=True)
    cutoff = (dt.date.today() - dt.timedelta(days=keep_days)).isoformat()
    new = new[new["date"].astype(str) >= cutoff].drop_duplicates("match_id", keep="last")
    new.sort_values(["date", "match_id"]).to_csv(ODDS_CSV, index=False)


def to_history_rows(day_matches: list[sources.Finished], players: names.PlayerIndex,
                    odds: dict[str, tuple]) -> list[dict]:
    """Doar meciurile terminate normal, in formatul data/results.csv.gz."""
    rows = []
    for f in day_matches:
        if not f.complete():
            continue
        w, l = f.winner_name, f.loser_name
        o = odds.get(f.match_id)
        ow = ol = None
        if o is not None:
            ow, ol = (o[0], o[1]) if f.winner == 1 else (o[1], o[0])
        w_slug, l_slug = players.slug(w, f.tour_type), players.slug(l, f.tour_type)
        if w_slug == l_slug:  # doi jucatori cu aceeasi cheie de nume - nu-i putem separa
            continue
        rows.append(asdict(HistoricMatch(
            date=f.date, tour_type=f.tour_type, tournament=f.tournament, tournament_slug=f.tournament_slug,
            match_id=f.match_id, winner_slug=w_slug, loser_slug=l_slug, winner_name=w, loser_name=l,
            score=f.score(), odds_winner=ow, odds_loser=ol,
        )))
        players.add(w, w_slug, f.tour_type, f.date)
        players.add(l, l_slug, f.tour_type, f.date)
    return rows


def update(days: int, today: dt.date | None = None) -> int:
    """Completeaza zilele lipsa din ultimele `days` zile (fara azi) si
    suprafetele turneelor noi. Intoarce numarul de meciuri noi."""
    DATA_DIR.mkdir(exist_ok=True)
    today = today or dt.date.today()
    results = load_results()
    have = set(results["date"].astype(str)) if not results.empty else set()
    surfaces = load_surfaces()
    players = names.PlayerIndex.from_results(results)
    odds = load_odds()

    new_rows: list[dict] = []
    for offset in range(days, 0, -1):  # cronologic, ca jucatorii noi sa-si pastreze slug-ul
        day = today - dt.timedelta(days=offset)
        iso = day.isoformat()
        if iso <= TE_LAST_DAY or (iso in have and offset > REFRESH_DAYS):
            continue
        day_matches = sources.fetch_day(day, players)
        rows = to_history_rows(day_matches, players, odds)
        new_rows += rows
        for f in day_matches:
            if f.surface and f.tournament_slug not in surfaces:
                surfaces[f.tournament_slug] = f.surface
        logger.info("%s: %d meciuri complete in istoric", day, len(rows))

    if new_rows:
        results = _save(results, new_rows)
    pd.DataFrame(sorted(surfaces.items()), columns=["tournament_slug", "surface"]).to_csv(SURFACES_CSV, index=False)
    logger.info("Istoric: %d meciuri, %d turnee", len(results), len(surfaces))
    return len(new_rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Actualizeaza istoricul de rezultate pentru Elo.")
    parser.add_argument("--days", type=int, default=10)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    added = update(args.days)
    if added == 0:
        # sursele au tacut (ca TennisExplorer in decembrie 2026, care a dat
        # "0 meciuri" zile la rand fara nicio eroare) - semnalam in Actions
        print("::warning::history.py: niciun meci nou in istoric - verifica BetExplorer / Superbet")


if __name__ == "__main__":
    main()
