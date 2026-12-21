# pariuri

Monorepo consolidating three former repos -- `andrei0182/bet`, `andrei0182/SuperBet`,
and `andrei0182/tenis` -- each merged in with its full git history preserved
(via `git filter-repo` + `git merge --allow-unrelated-histories`, not squashed
or copy-pasted).

## Structure

```
football/
├── betexplorer/             # scraper package, from bet/betscraper/
├── superbet/                # scraper package, from SuperBet/superbet_scraper/
├── scrape_betexplorer.py    # from bet/main.py
├── scrape_superbet.py       # from SuperBet/main.py
├── daily_recommendations.py # cross-references both sources, sends the email
├── check_results.py         # backfills results for past pending picks
└── recommendations_log.csv  # persistent picks/results log (history preserved)

tennis/
├── tenis_scraper/
├── main.py
├── check_results.py
├── send_report_email.py
└── stats/picks_log.csv      # persistent picks/results log (history preserved)

.github/workflows/
├── daily-football.yml       # runs football/ pipeline, single checkout, no cross-repo checkout
└── daily-tennis.yml         # runs tennis/ pipeline

requirements.txt              # single unified dependency list for both pipelines
```

## Football pipeline

Previously required checking out `andrei0182/bet` alongside `andrei0182/SuperBet`
in CI. Now everything lives in `football/` in this repo, so the workflow does a
single checkout and runs both scrapers with `--output` pointed at separate
subdirectories (`football/betexplorer_output/`, `football/superbet_output/`) to
avoid collisions, then feeds both into `daily_recommendations.py`.

## Tennis pipeline

Content and structure under `tennis/` are unchanged from the original
`andrei0182/tenis` repo; only its location (now nested under `tennis/`) and the
workflow that drives it (`.github/workflows/daily-tennis.yml`, updated paths)
changed.

### Data sources (since 21.12.2026)

TennisExplorer shut down in December 2026: every URL now redirects to
flashscore.com. From 16.12, the daily runs found "0 matches" without raising an
error. The tennis pipeline now uses these sources:

| What | Source | Code |
|---|---|---|
| Matches and odds offered | Superbet (unchanged) | `tenis_scraper/events.py` |
| Daily schedule, surface, average market odds | BetExplorer `/tennis/next/` | `tenis_scraper/betexplorer.py` |
| Results (set scores, retirements) | BetExplorer `/tennis/results/`, plus Superbet's `finished` index for UTR and ITF qualifying | `tenis_scraper/results.py` |
| Form, H2H, surface record | computed from `data/results.csv.gz` | `tenis_scraper/localdetail.py` |
| Player identity | name key matched to the old TennisExplorer slugs; new players get `/player/x-...` | `tenis_scraper/names.py` |

Changes from the TennisExplorer era:
- There is no ranking any more. The composite estimate uses the Elo
  probability in its place, with the same weight.
- The surface record covers the last 12 months instead of the current season.
- The "Superbet vs market" test now compares against BetExplorer's average
  odds. These can differ slightly from TennisExplorer's average.
- `backtest.py` still reads TennisExplorer pages, so it only works on the old
  saved data.

## Setup

```bash
pip install -r requirements.txt
```

Both workflows are also triggerable manually via `workflow_dispatch` from the
Actions tab, useful for testing outside the 03-09 Romania-time morning window.
