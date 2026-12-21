"""Teste offline pentru sursele care inlocuiesc TennisExplorer (inchis in
decembrie 2026): BetExplorer (pagini reale salvate pe 21.12.2026 in
tests/fixtures/be_*.html), Superbet "finished", identitatea jucatorilor si
datele de meci calculate din istoric.
Ruleaza: cd tennis && python -m unittest tests.new_sources_test"""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import check_results  # noqa: E402
import history  # noqa: E402
import main  # noqa: E402
from tenis_scraper import betexplorer as be  # noqa: E402
from tenis_scraper import names  # noqa: E402
from tenis_scraper import results as sources  # noqa: E402
from tenis_scraper.localdetail import LocalHistory  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _finished(**kw) -> sources.Finished:
    base = dict(date="2026-12-15", tour_type="atp-single", tournament="Blumenau challenger",
                tournament_slug="/tennis/challenger-men-singles/blumenau/2026/", surface="Clay",
                match_id="be:abc123", home="Martins E.", away="Wong T. F.", status="FIN", winner=2,
                sets=[(3, 6), (1, 6)])
    base.update(kw)
    return sources.Finished(**base)


class BetExplorerParsingTests(unittest.TestCase):
    def setUp(self):
        self.results = be.parse_page((FIXTURES / "be_results_2026-12-14.html").read_text(encoding="utf-8"))

    def test_results_page(self):
        m = next(x for x in self.results if x.home == "Martins E.")
        self.assertEqual((m.away, m.winner, m.sets, m.status, m.surface, m.category, m.tournament),
                         ("Wong T. F.", 2, [(3, 6), (1, 6)], "FIN", "Clay", "Challenger Men - Singles", "Blumenau"))
        self.assertEqual(m.tour_type, "atp-single")
        self.assertEqual(m.tournament_slug, "/tennis/challenger-men-singles/blumenau/2026/")
        self.assertEqual(m.score_text(), "6-3 6-1")  # din perspectiva castigatorului

    def test_retired_walkover_cancelled_and_doubles(self):
        ret = next(x for x in self.results if x.home == "Sverzut Corsini L.")
        self.assertEqual((ret.status, ret.winner, ret.sets), ("RET", 1, [(5, 2)]))
        statuses = {x.status for x in self.results}
        self.assertTrue({"FIN", "RET", "WO", "CAN"} <= statuses)
        self.assertTrue(any(not x.is_single for x in self.results))

    def test_tiebreak_points_are_dropped(self):
        ng = next(x for x in self.results if x.home == "Landaluce M.")
        self.assertEqual(ng.sets, [(4, 0), (4, 2), (3, 4), (4, 2)])  # "3<sup>4</sup>:4"

    def test_schedule_has_average_odds(self):
        nxt = be.parse_page((FIXTURES / "be_next_2026-12-22.html").read_text(encoding="utf-8"))
        m = next(x for x in nxt if x.home == "Dzhavakian Y.")
        self.assertEqual((m.away, m.odds_home, m.odds_away, m.status, m.surface), ("Matsuda R.", 2.98, 1.36, "", "Hard"))
        self.assertEqual(m.when, dt.datetime(2026, 12, 22, 3, 30))


class NamesTests(unittest.TestCase):
    def test_key_ignores_extra_initials_case_and_accents(self):
        self.assertEqual(names.key("Ambrogi L. E."), names.key("Ambrogi L."))
        self.assertEqual(names.key("Andrade da Silva L."), names.key("Andrade Da Silva L."))
        self.assertEqual(names.key("Müller J."), names.key("Muller J."))
        self.assertNotEqual(names.key("Wang Y."), names.key("Wang X."))

    def test_index_maps_old_slugs_and_full_names(self):
        results = pd.DataFrame([
            dict(date="2026-12-01", tour_type="atp-single", winner_name="Andrade Da Silva L.",
                 winner_slug="/player/andrade-da-silva/", loser_name="Brooksby J.", loser_slug="/player/brooksby/"),
        ])
        idx = names.PlayerIndex.from_results(results)
        self.assertEqual(idx.slug("Andrade da Silva L.", "atp-single"), "/player/andrade-da-silva/")
        self.assertEqual(idx.short_from_full("Lucas Andrade da Silva"), "Andrade da Silva L.")
        self.assertEqual(idx.short_from_full("Jenson Brooksby"), "Brooksby J.")
        self.assertEqual(idx.slug("Coats T."), "/player/x-coats-t/")  # jucator nou: slug sintetic stabil


class FinishedTests(unittest.TestCase):
    def test_complete_rules(self):
        self.assertTrue(_finished().complete())
        self.assertEqual(_finished().score(), "6-3 6-1")
        self.assertFalse(_finished(status="RET", sets=[(5, 2)]).complete())
        self.assertFalse(_finished(sets=[(4, 0), (4, 2), (3, 4), (4, 2)], winner=1).complete())  # format scurt
        # super tie-break: BetExplorer cu puncte, Superbet ca un game
        self.assertTrue(_finished(sets=[(6, 4), (4, 6), (10, 7)], winner=1).complete())
        self.assertTrue(_finished(sets=[(3, 6), (6, 0), (1, 0)], winner=1).complete())

    def test_superbet_event(self):
        event = {
            "event_id": 16206091,
            "fixture": {"tournament_id": 7, "event_name": "Theo Coats·Freddy Blaydes", "utc_date": "2026-12-15T09:00:00Z"},
            "inplay_stats": {"home_team_score": "2", "away_team_score": "0",
                             "periods": [{"num": 2, "home_team_score": "6", "away_team_score": "3"},
                                         {"num": 1, "home_team_score": "6", "away_team_score": "2"}]},
            "inplay_stats_metadata": {"status": "FINISHED", "event_status_label": "END"},
        }
        f = sources._from_superbet(event, {7: ("utr-m", "utr-m-newport-beach-sua")}, names.PlayerIndex())
        self.assertEqual((f.home, f.away, f.sets, f.winner, f.tour_type, f.match_id, f.date),
                         ("Coats T.", "Blaydes F.", [(6, 2), (6, 3)], 1, "atp-single", "sb:16206091", "2026-12-15"))
        self.assertIn("UTR", f.tournament)
        self.assertIsNone(sources._from_superbet(event, {7: ("utr-m", "utr-m-newport-beach-sua-dublu")}, names.PlayerIndex()))


class HistoryRowsTests(unittest.TestCase):
    def test_history_rows_link_old_slugs_and_odds(self):
        idx = names.PlayerIndex()
        idx.add("Wong T. F.", "/player/wong-tsz/", "atp-single", "2026-12-01")
        rows = history.to_history_rows(
            [_finished(), _finished(match_id="be:x", status="RET", sets=[(5, 2)])], idx,
            {"be:abc123": (3.1, 1.35, "Martins E.", "Wong T. F.")})
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["winner_slug"], r["loser_slug"], r["score"], r["odds_winner"], r["odds_loser"]),
                         ("/player/wong-tsz/", "/player/x-martins-e/", "6-3 6-1", 1.35, 3.1))


class LocalDetailTests(unittest.TestCase):
    def setUp(self):
        rows = [
            ("2026-12-10", "/player/a/", "Alpha A.", "/player/b/", "Beta B.", "6-3 6-4", "Clay"),
            ("2026-12-12", "/player/b/", "Beta B.", "/player/a/", "Alpha A.", "7-6 6-4", "Hard"),
            ("2026-12-13", "/player/a/", "Alpha A.", "/player/c/", "Gamma C.", "6-0 6-0", "Hard"),
            ("2026-12-20", "/player/a/", "Alpha A.", "/player/c/", "Gamma C.", "6-0 6-0", "Hard"),  # dupa ziua meciului
        ]
        self.matches = pd.DataFrame(rows, columns=["date", "winner_slug", "winner_name", "loser_slug", "loser_name",
                                                   "score", "surface"]).assign(tournament="T")

    def test_detail_from_history(self):
        local = LocalHistory.from_matches(self.matches)
        d = local.detail("/player/a/", "Alpha A.", "/player/b/", "Beta B.", "", dt.date(2026, 12, 14))
        self.assertEqual([m.won for m in d.player1_recent], [True, False, True])  # cel mai recent primul
        self.assertEqual(d.player1_recent[0].date, "13.12.2026")
        self.assertEqual(d.surface_balance, {"Clay": ("1/0", "0/1"), "Hard": ("1/1", "1/0")})
        self.assertEqual(len(d.h2h_matches), 2)
        self.assertEqual(d.h2h_matches[0].winner, "Beta B.")
        self.assertEqual(d.surface, "Hard")  # din ultimul meci al saptamanii
        self.assertEqual(main._matches_played_within(d.player1_recent, dt.date(2026, 12, 14)), 2)
        p, _ = main._h2h_probability(d.h2h_matches, d.player1.name, "Hard", 2026)
        self.assertAlmostEqual(p, 4 / 9, places=3)  # victoria lui Beta e pe Hard (x1.5)


class CheckResultsTests(unittest.TestCase):
    def setUp(self):
        check_results._PLAYERS = names.PlayerIndex()

    def tearDown(self):
        check_results._PLAYERS = None

    def _row(self, **kw):
        base = dict(date="2026-12-15", player1="Eric Martins", player2="Tsz Fu Wong",
                    recommended_player="Tsz Fu Wong", opponent="Eric Martins", te_match_id="", games_line="8.5")
        base.update(kw)
        return pd.Series(base)

    def test_find_and_resolve(self):
        other = _finished(match_id="be:zzz", home="Bogo E.", away="Oliveira da Silva D.")
        f = check_results.find_finished(self._row(), [other, _finished()])
        self.assertEqual(f.match_id, "be:abc123")
        self.assertEqual(check_results.resolve_finished(self._row(), f), ("won", "2:0"))
        self.assertEqual(check_results.resolve_finished(self._row(recommended_player="Eric Martins",
                                                                  opponent="Tsz Fu Wong"), f), ("lost", "0:2"))
        games = check_results.resolve_games(self._row(), check_results.detail_from_finished(f))
        self.assertEqual(games, ("won", "12", "6-3 6-1"))

    def test_retired_and_walkover(self):
        ret = _finished(status="RET", winner=2, sets=[(6, 1), (5, 5)])
        self.assertEqual(check_results.resolve_finished(self._row(), ret), ("won", "0:1 ret."))
        self.assertEqual(check_results.resolve_games(self._row(), check_results.detail_from_finished(ret))[0], "void")
        self.assertEqual(check_results.resolve_finished(self._row(), _finished(status="WO", sets=[])), ("void", "WO"))

    def test_be_id_has_priority(self):
        f = _finished(match_id="be:id1")
        g = _finished(match_id="be:id2")
        self.assertEqual(check_results.find_finished(self._row(te_match_id="be:id2"), [f, g]).match_id, "be:id2")


class EloSubstituteTests(unittest.TestCase):
    def test_unknown_player_gives_none(self):
        import elo
        book = elo.EloBook()
        book.update("/player/a/", "/player/b/", "Hard")
        self.assertIsNone(main._elo_probability(book, "/player/a/", "/player/x-new/", "Hard"))
        self.assertGreater(main._elo_probability(book, "/player/a/", "/player/b/", "Hard"), 0.5)


if __name__ == "__main__":
    unittest.main()
