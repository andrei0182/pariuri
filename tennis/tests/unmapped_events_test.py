"""Turneele care lipsesc din mapping-ul Superbet se recupereaza dupa category_id.
Ruleaza: python tests/unmapped_events_test.py"""
import datetime as dt
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from tenis_scraper import events


def _event(tournament_id, category_id):
    return {"fixture": {"tournament_id": tournament_id, "category_id": category_id, "event_name": "A·B"}}


def test_unmapped_grouped_by_category():
    feed = [_event(1, 3), _event(106122, 3), _event(106118, 2), _event(64509, 1530), _event(5, 9999)]
    with mock.patch.object(events, "fetch_events", return_value=feed), \
            mock.patch.object(events.logger, "warning") as warning:
        result = events.fetch_unmapped_events(dt.date(2027, 1, 2), {1})
    assert result == {"atp": [feed[1]], "wta": [feed[2]]}
    assert warning.call_args.args[1] == {9999: "A·B"}


if __name__ == "__main__":
    test_unmapped_grouped_by_category()
    print("OK")
