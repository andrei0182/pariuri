"""Verifica recomandarile din stats/picks_log.csv care sunt inca "pending"
si completeaza ce s-a intamplat de fapt.

DIN 21.12.2026: TennisExplorer s-a inchis (redirect spre flashscore.com), deci
rezultatele vin din BetExplorer + Superbet (tenis_scraper/results.py): cautam
meciul dupa numele celor doi jucatori in zilele D-1 .. D+1 fata de data
pick-ului (sursele sunt pe fusuri orare diferite). Id-ul "be:..." salvat de
main.py, cand exista, are prioritate. Descrierea de mai jos e cea veche (TE).

Nu exista o pagina de "scor live" pe TennisExplorer pe care s-o folosim
direct. In schimb, refolosim exact mecanismul deja existent pentru "forma
recenta": pagina match-detail a perechii ne da din nou lista de meciuri
RECENTE ale fiecarui jucator (cu scor si victorie/infrangere deja deduse
de tennisexplorer._annotate_won) - dupa ce meciul nostru s-a jucat, el
apare in capul acelei liste, cu adversarul potrivit.

Ruleaza INAINTE de generarea raportului de azi (vezi workflow-ul), la fel
ca la proiectul SuperBet de fotbal (check_results.py de acolo, acelasi
tipar). Sigur de rulat de mai multe ori - rândurile deja rezolvate sunt
sarite, iar un meci negasit inca (nejucat, sau nepotrivit) ramane pur si
simplu "pending" pentru rularea urmatoare.
"""
from __future__ import annotations

import re
import sys
import unicodedata
from datetime import date as Date
from datetime import timedelta
from pathlib import Path

import pandas as pd

import market_value
import model90
import player_history
import underdog
from tenis_scraper import names, tennisexplorer
from tenis_scraper import results as sources

LOG_PATH = Path("stats") / "picks_log.csv"
LOG_COLUMNS = [
    "date", "tournament", "player1", "player2", "recommended_player", "opponent",
    "edge_pp", "rec_odds", "comp_pct", "games_line", "games_odds",
    "te_match_id", "result", "score", "checked_at",
    "set_scores", "rec_games", "games_result",
]

# Cate zile inapoi mai incercam sa completam games_result pentru pick-uri deja
# rezolvate (won/lost) dar fara scor pe seturi - ex. cele logate inainte sa
# existe coloana, sau cand parse_set_scores n-a gasit nimic. Dupa atat, le
# lasam goale ca sa nu re-fetch-uim la nesfarsit pagini pe care nu le putem citi.
GAMES_BACKFILL_DAYS = 14
# Un pick inca "pending" dupa atatea zile (walkover, meci anulat, meci negasit
# in surse) e marcat "void" - altfel ramane blocat si e re-cautat zilnic.
# 10 (era 5): sa prinda si pick-urile ramase in asteptare cat a fost cazut
# TennisExplorer (15-21.12.2026); Superbet pastreaza rezultatele ~14 zile.
VOID_AFTER_DAYS = 10
# Pick-urile marcate "void" doar pentru ca n-aveam sursa de rezultate (cat a
# fost cazut TennisExplorer) se redeschid o data: void fara scor, verificat in
# intervalul de mai jos. Dupa ce sunt reverificate primesc alt checked_at, deci
# nu se mai redeschid.
OUTAGE_VOID_CHECKED = ("2026-12-16", "2026-12-21")
OUTAGE_REOPEN_FROM = "2026-12-06"
# La fel pentru pick-urile underdog din 17-20.12.2026: vechiul cod le-a lasat
# "no_data", iar acestea nu erau reverificate niciodata, doar anulate dupa
# VOID_AFTER_DAYS. (interval date pick, interval checked_at al anularii)
NO_DATA_PICK_DATES = ("2026-12-17", "2026-12-20")
NO_DATA_VOID_CHECKED = ("2026-12-28", "2026-12-31")


def normalize_name(name: str) -> str:
    """Acelasi tip de normalizare ca la proiectul de fotbal, dar adaptata
    pentru nume de persoane (nu echipe) - pastram doar tokeni-i, fara sa
    ne bazam pe nume de familie unic (pot fi comune)."""
    if not isinstance(name, str):
        return ""
    normalized = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    normalized = normalized.lower().strip()
    normalized = re.sub(r"[.\-']", " ", normalized)
    return " ".join(normalized.split())


def names_overlap(name_a: str, name_b: str) -> bool:
    """True daca cele doua nume normalizate au cel putin un token in comun
    (de obicei numele de familie) - heuristica, la fel ca restul
    matching-ului de nume din proiect (vezi _normalize_name_for_matching
    din tennisexplorer.py)."""
    tokens_a, tokens_b = set(normalize_name(name_a).split()), set(normalize_name(name_b).split())
    if not tokens_a or not tokens_b:
        return False
    return bool(tokens_a & tokens_b)


def load_log(path: Path = LOG_PATH, columns: list[str] = LOG_COLUMNS) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    return pd.read_csv(path, dtype=str)


def save_log(df: pd.DataFrame, path: Path = LOG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)


def _te_match_id(row: pd.Series) -> int | None:
    te_match_id = row.get("te_match_id")
    if pd.isna(te_match_id) or not str(te_match_id).strip():
        return None
    try:
        return int(float(te_match_id))
    except ValueError:
        return None


_DAY_CACHE: dict[Date, list[sources.Finished]] = {}
_PLAYERS: names.PlayerIndex | None = None


def _players() -> names.PlayerIndex:
    global _PLAYERS
    if _PLAYERS is None:
        import history
        _PLAYERS = names.PlayerIndex.from_results(history.load_results())
    return _PLAYERS


def _finished_on(day: Date) -> list[sources.Finished]:
    if day not in _DAY_CACHE:
        _DAY_CACHE[day] = sources.fetch_day(day, _players())
    return _DAY_CACHE[day]


def _same(full_name: str, short: str) -> bool:
    """Nume Superbet complet ("Diane Parry") vs nume "Parry D." - cheie exacta
    daca se poate, altfel nume de familie comun."""
    if names.key(_players().short_from_full(full_name)) == names.key(short):
        return True
    return names.same_player(full_name, short)


def find_finished(row: pd.Series, candidates: list[sources.Finished]) -> sources.Finished | None:
    match_id = str(row.get("te_match_id", "") or "")
    if match_id.startswith("be:"):
        hit = next((f for f in candidates if f.match_id == match_id), None)
        if hit is not None:
            return hit
    # recomandatul si adversarul sunt mereu completati; player1/player2 nu in toate testele vechi
    p1, p2 = row.get("recommended_player", ""), row.get("opponent", "")
    if not (isinstance(p1, str) and p1 and isinstance(p2, str) and p2):
        p1, p2 = row.get("player1", ""), row.get("player2", "")
    if not (isinstance(p1, str) and p1 and isinstance(p2, str) and p2):
        return None
    for f in candidates:
        if (_same(p1, f.home) and _same(p2, f.away)) or (_same(p1, f.away) and _same(p2, f.home)):
            return f
    return None


def detail_from_finished(f: sources.Finished) -> tennisexplorer.MatchDetailData:
    """Rezultatul in formatul vechi (MatchDetailData), ca resolve_games sa
    ramana acelasi. player1 = home."""
    return tennisexplorer.MatchDetailData(
        player1=tennisexplorer.PlayerProfile(name=f.home), player2=tennisexplorer.PlayerProfile(name=f.away),
        set_scores=list(f.sets), retired=f.status != "FIN",
    )


def resolve_finished(row: pd.Series, f: sources.Finished) -> tuple[str, str]:
    """("won"/"lost"/"void", scor in seturi din perspectiva jucatorului
    recomandat, ex. "2:1"). Abandon: rezultatul ramane (ca la TennisExplorer,
    unde abandonul aparea in forma cu castigator); walkover / anulat: void."""
    if f.status in ("WO", "CAN") or f.winner not in (1, 2):
        return "void", f.status
    detail = detail_from_finished(f)
    side = _recommended_side(row, detail)
    if side is None:
        return "pending", ""
    home_sets = sum(a > b for a, b in f.sets)
    away_sets = sum(b > a for a, b in f.sets)
    mine, theirs = (home_sets, away_sets) if side == 1 else (away_sets, home_sets)
    score = f"{mine}:{theirs}" + (" ret." if f.status == "RET" else "")
    return ("won" if f.winner == side else "lost"), score


def _recommended_side(row: pd.Series, detail: tennisexplorer.MatchDetailData) -> int | None:
    """1 sau 2 - pe ce parte a paginii match-detail e jucatorul recomandat.
    None daca nu putem spune (nume formatat foarte diferit) - nu ghicim."""
    recommended = row.get("recommended_player", "")
    if names_overlap(recommended, detail.player1.name):
        return 1
    if names_overlap(recommended, detail.player2.name):
        return 2
    return None


def resolve_pick(row: pd.Series, detail: tennisexplorer.MatchDetailData) -> tuple[str, str]:
    """Cauta rezultatul unei recomandari in lista de meciuri recente ale
    jucatorului recomandat de pe pagina match-detail (acelasi te_match_id
    salvat la momentul recomandarii), dupa o intrare al carei adversar se
    potriveste cu cel salvat. Returneaza ("pending", "") daca nu gasim inca
    nimic (meci nejucat, sau lista inca neactualizata pe TennisExplorer)."""
    side = _recommended_side(row, detail)
    if side is None:
        return "pending", ""
    candidate_matches = detail.player1_recent if side == 1 else detail.player2_recent

    opponent = row.get("opponent", "")
    for m in candidate_matches:
        if names_overlap(opponent, m.opponent) and m.won is not None:
            return ("won" if m.won else "lost"), m.score

    return "pending", ""


def resolve_games(row: pd.Series, detail: tennisexplorer.MatchDetailData) -> tuple[str, str, str]:
    """Rezultatul pariului "Peste {games_line} game-uri" pe jucatorul
    recomandat (linia e per jucator, NU total meci - vezi
    _COL_GAMES_LINE_P1 din send_report_email.py). Numara game-urile
    castigate de el din scorul pe seturi al meciului.
    Returneaza (games_result, rec_games, set_scores) - toate "" daca nu
    avem scorul pe seturi sau linia. games_result e "void" la abandon/
    walkover (casele anuleaza de obicei piata de game-uri in cazul asta)."""
    if not detail.set_scores:
        return "", "", ""
    side = _recommended_side(row, detail)
    if side is None:
        return "", "", ""

    set_scores = " ".join(f"{a}-{b}" if side == 1 else f"{b}-{a}" for a, b in detail.set_scores)
    rec_games = sum(a if side == 1 else b for a, b in detail.set_scores)

    if detail.retired:
        return "void", str(rec_games), set_scores
    try:
        line = float(row.get("games_line"))
    except (TypeError, ValueError):
        return "", str(rec_games), set_scores
    if pd.isna(line):
        return "", str(rec_games), set_scores
    if str(row.get("games_bet", "")) == "opp_under":
        # pariul e "adversarul face SUB linie" (model90.py)
        opp_games = sum(b if side == 1 else a for a, b in detail.set_scores)
        return ("won" if opp_games < line else "lost"), str(rec_games), set_scores
    return ("won" if rec_games > line else "lost"), str(rec_games), set_scores


def _profit_units(rows: pd.DataFrame, result_col: str, odds_col: str) -> float:
    """Profit la miza fixa de 1 unitate: +(cota-1) la castig, -1 la pierdere."""
    odds = pd.to_numeric(rows[odds_col], errors="coerce")
    priced = odds.notna()  # fara cota nu stim profitul: o pierdere fara cota ar conta -1, un castig 0
    won = rows[result_col] == "won"
    return float((odds[priced] - 1).where(won[priced], -1).sum())


def print_summary(log: pd.DataFrame) -> None:
    resolved = log[log["result"].isin(["won", "lost"])]
    if not resolved.empty and "rec_odds" in log.columns:
        win_rate = (resolved["result"] == "won").mean()
        profit = _profit_units(resolved, "result", "rec_odds")
        print(
            f"\nCastigator meci: {len(resolved)} recomandari confirmate, {win_rate:.0%} castigate, "
            f"profit {profit:+.2f} unitati (miza 1)."
        )
    games = log[log["games_result"].isin(["won", "lost"])]
    if "games_excluded" in log.columns:
        games = games[games["games_excluded"].fillna("") == ""]
    if "filter_pass" in log.columns:  # log-ul de outsideri: doar ce trece de filtru
        games = games[games["filter_pass"].astype(str) == "True"]
    if not games.empty:
        win_rate = (games["games_result"] == "won").mean()
        priced = int(pd.to_numeric(games["games_odds"], errors="coerce").notna().sum())
        if priced == 0:
            profit_text = "profit necunoscut (fara cote)"
        else:
            profit_text = f"profit {_profit_units(games, 'games_result', 'games_odds'):+.2f} unitati (miza 1)"
            if priced < len(games):
                profit_text += f" pe {priced} din {len(games)} cu cota"
        print(f"Peste game-uri jucator: {len(games)} confirmate, {win_rate:.0%} castigate, {profit_text}.")


def main() -> None:
    for path, columns in ((LOG_PATH, LOG_COLUMNS), (underdog.LOG_PATH, underdog.LOG_COLUMNS),
                          (player_history.LOG_PATH, player_history.LOG_COLUMNS),
                          (market_value.LOG_PATH, market_value.LOG_COLUMNS),
                          (model90.LOG_PATH, model90.LOG_COLUMNS)):
        print(f"\n== {path} ==")
        check_log(path, columns)


def check_log(path: Path, columns: list[str]) -> None:
    log = load_log(path, columns)
    if log.empty:
        print(f"Niciun rand in {path} inca -- nimic de verificat.")
        return
    for col in columns:
        if col not in log.columns:
            log[col] = ""
    log = log[columns + [c for c in log.columns if c not in columns]]

    today = Date.today()
    today_str = today.isoformat()
    reopen = (log["result"] == "void") & (log["score"].fillna("") == "") & (log["date"] >= OUTAGE_REOPEN_FROM) \
        & log["checked_at"].fillna("").between(*OUTAGE_VOID_CHECKED)
    reopen_no_data = (log["result"] == "void") & (log["score"].fillna("") == "") \
        & log["date"].between(*NO_DATA_PICK_DATES) & log["checked_at"].fillna("").between(*NO_DATA_VOID_CHECKED)
    reopen |= reopen_no_data
    if reopen.any():
        log.loc[reopen, "result"] = "pending"
        log.loc[reopen & (log["games_result"] == "void"), "games_result"] = ""
        print(f"Redeschid {int(reopen.sum())} pick-uri anulate cat a lipsit sursa de rezultate (TennisExplorer).")
    backfill_from = (today - timedelta(days=GAMES_BACKFILL_DAYS)).isoformat()
    void_before = (today - timedelta(days=VOID_AFTER_DAYS)).isoformat()
    stale = log.index[log["result"].isin(["pending", "no_data"]) & (log["date"] < void_before)
                      & (log["games_result"].isna() | (log["games_result"] == ""))
                      & ~reopen_no_data]  # redeschise acum: intai le verificam o data
    for idx in stale:
        log.loc[idx, "result"] = "void"
        log.loc[idx, "games_result"] = "void"
        log.loc[idx, "checked_at"] = today_str
        print(f"  {log.loc[idx, 'recommended_player']} ({log.loc[idx, 'date']}): "
              f"fara rezultat dupa {VOID_AFTER_DAYS} zile -> void")
    if len(stale):
        save_log(log, path)
    # "no_data" inca in termen = netestat cu sursele noi, deci se verifica normal.
    log.loc[log["result"] == "no_data", "result"] = "pending"
    games_missing = log["games_result"].isna() | (log["games_result"] == "")

    is_pending = (log["result"] == "pending") & (log["date"] < today_str)
    needs_games = log["result"].isin(["won", "lost"]) & games_missing & (log["date"] >= backfill_from)
    if "games_line" not in columns:  # log fara pariu la game-uri (ex. market_value)
        needs_games &= False
    to_check = log[is_pending | needs_games]
    if to_check.empty:
        print("Nimic 'pending' din zile anterioare si nimic de completat la game-uri.")
        print_summary(log)
        return

    print(f"Verific {len(to_check)} pick-uri (pending sau fara rezultat la game-uri)...")
    for idx in to_check.index:
        row = log.loc[idx]
        p1, p2 = row["player1"], row["player2"]
        rec = row["recommended_player"]

        try:
            pick_day = Date.fromisoformat(str(row["date"]))
        except ValueError:
            continue
        candidates = [f for d in (-1, 0, 1) if (day := pick_day + timedelta(days=d)) < today
                      for f in _finished_on(day)]
        finished = find_finished(row, candidates)
        if finished is None:
            continue
        detail = detail_from_finished(finished)

        if row["result"] == "pending":
            result, score = resolve_finished(row, finished)
            if result == "pending":
                continue
            log.loc[idx, "result"] = result
            log.loc[idx, "score"] = score
            log.loc[idx, "checked_at"] = today_str
            print(f"  {p1} vs {p2} -> {rec}: {result} ({score})")

        games_result, rec_games, set_scores = ("", "", "") if "games_line" not in columns else resolve_games(log.loc[idx], detail)
        if games_result:
            log.loc[idx, "games_result"] = games_result
            log.loc[idx, "rec_games"] = rec_games
            log.loc[idx, "set_scores"] = set_scores
            print(
                f"  {p1} vs {p2} -> {rec} peste {row.get('games_line', '?')} game-uri: "
                f"{games_result} ({rec_games} game-uri, {set_scores})"
            )

    save_log(log, path)
    print_summary(log)


if __name__ == "__main__":
    main()
