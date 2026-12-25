import unittest

import cine_dashboard as cd
import personal_recommender as pr


class PrewatchForecastTests(unittest.TestCase):
    def setUp(self):
        self.db = {
            "items": {tt: {"imdb_id": tt, "category": "movie"} for tt in ("new", "seen", "rated", "unknown")},
            "watched_imdb": ["seen"],
            "ratings_imdb": {"rated": 8},
        }
        self.db["items"]["series"] = {"imdb_id": "series", "category": "show"}
        self.scores = {tt: {"ml": 3.24, "psi": 0} for tt in ("new", "seen", "rated", "series")}

    def update(self, now):
        return pr.update_prewatch_forecasts(self.db, self.scores, self.db["ratings_imdb"], now=now)

    def test_no_historical_backfill_or_fictitious_zero_psi(self):
        self.assertEqual(self.update(100), 1)
        self.assertEqual(self.update(101), 0)
        self.assertEqual(self.db["prewatch_imdb"], {"new": {"ml": 3.24, "psi": None, "at": 100}})

    def test_last_independent_forecast_survives_delayed_vote_partial_sync_and_revision(self):
        self.update(100)
        self.scores["new"] = {"ml": 3.91, "psi": 68}
        self.update(105)
        cd.merge_trakt_state(self.db, {"new"}, {}, {"new": 106})
        for watched, votes in [(set(), {}), ({"new"}, {"new": 9}), ({"new"}, {"new": 7})]:
            cd.merge_trakt_state(self.db, watched, votes)
            self.scores["new"] = {"ml": 4.9, "psi": 91}
            self.update(110)
        self.assertEqual(self.db["prewatch_imdb"]["new"], {"ml": 3.91, "psi": 68, "at": 105})
        self.assertEqual(self.db["ratings_imdb"]["new"], 7)

    def test_backdated_watch_before_snapshot_invalidates_forecast_even_if_rating_is_recent(self):
        self.update(100)
        events = {}
        cd._record_movie_event(events, "new", "1970-01-01T00:01:55.000Z")
        cd._record_movie_event(events, "new", "1970-01-01T01:01:30+01:00")
        cd.merge_trakt_state(self.db, {"new"}, {"new": 6}, events)
        self.update(120)
        self.assertNotIn("new", self.db["prewatch_imdb"])
        self.assertIn("new", self.db["watched_imdb"])
