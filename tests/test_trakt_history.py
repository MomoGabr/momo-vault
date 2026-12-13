import unittest
from unittest.mock import patch

import cine_dashboard as cd
import personal_recommender as pr


class TraktHistoryTests(unittest.TestCase):
    def test_recent_window_keeps_older_history_and_updates_explicit_votes(self):
        ids = [f"tt{i:07d}" for i in range(50)]
        db = {"watched_imdb": ids, "ratings_imdb": {ids[0]: 10, ids[-1]: 6}}
        recent = set(ids[-24:]) | {"new"}
        votes = {ids[-1]: 8, "new": 7, "unfinished_show": 9}
        for _ in range(2):
            watched, ratings, complete = cd.merge_trakt_state(db, recent, votes)
            self.assertFalse(complete)
            self.assertEqual(watched, set(ids) | {"new"})
            self.assertEqual(ratings, {ids[0]: 10, **votes})
            self.assertEqual(db["watched_imdb"], sorted(watched))
            self.assertEqual(db["ratings_imdb"], ratings)

    def test_missing_or_invalid_votes_cannot_clear_ratings(self):
        db = {"watched_imdb": ["a"], "ratings_imdb": {"a": 9}}
        for seen, votes in [(set(), {}), ({"a"}, {}), ({"a"}, {"a": None})]:
            self.assertEqual(cd.merge_trakt_state(db, seen, votes), ({"a"}, {"a": 9}, False))
        self.assertEqual(cd.merge_trakt_state(db, {"a"}, {"a": 7}), ({"a"}, {"a": 7}, True))

    def test_watched_cards_survive_below_threshold_and_deduplication(self):
        def card(tt):
            return {"id": tt, "imdb_id": tt, "it_title": tt, "category": "movie",
                    "recommendations": [{"creator": "MovieLens"}]}

        db = {"items": {tt: card(tt) for tt in ["seen", "unseen"]}, "watched_imdb": ["seen", "missing"]}
        scores = {"seen": {"psi": 50, "ml": 2.0}}
        with patch.object(pr, "compute_personal_scores", return_value=scores), \
             patch.object(pr, "_fetch_imdb_quick_card", return_value=card("missing")), \
             patch.object(pr, "populate_similar_items_in_db"):
            pr.sync_personal_recommendations_to_db(db, {"seen": 4})
        items = cd.normalize_and_deduplicate_items(db["items"], db["watched_imdb"])
        self.assertEqual({x["imdb_id"] for x in items.values()}, {"seen", "missing"})
        self.assertTrue(all(not x["recommendations"] for x in items.values()))
