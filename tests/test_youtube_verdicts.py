import unittest
from unittest.mock import patch

import cine_dashboard as cd
import daily_sync as ds
import multi_creator_scanner as mcs
import video_verdict as vv


class TitleExtractorTests(unittest.TestCase):
    def test_extracts_clean_single_movie_titles_and_directors(self):
        cases = [
            ("Victorlaszlo88", "MovieBlog- 988: Recensione Alien- Romulus", ("Alien: Romulus", "")),
            ("Victorlaszlo88", "MovieBlog Cult- Recensione Se7en", ("Se7en", "")),
            ("Victorlaszlo88", "MovieBlog- 720: Recensione Storia di un Matrimonio", ("Storia di un Matrimonio", "")),
            ("Victorlaszlo88", "MovieBlog- 1130: Recensione Le Nuove Disavventure di Cliff Booth ", ("Le Nuove Disavventure di Cliff Booth", "")),
            ("Victorlaszlo88", "MovieBlog- 1099: Recensione La Fine di Oak Street", ("La Fine di Oak Street", "")),
            ("Victorlaszlo88", "MovieBlog- 546: Recensione Monolith #SupportaMonolith", ("Monolith", "")),
            ("Victorlaszlo88", "MovieBlog- 124: Recensione Titanic ft TheGabinka707 (vincitrice concorso 5000 iscritti)", ("Titanic", "")),
            ("Victorlaszlo88", "MovieBlog- 830: Recensione Non Aprite Quella Porta (2022)", ("Non Aprite Quella Porta", "")),
            ("Victorlaszlo88", "MovieBlog 547- Recensione Dunkirk (SENZA SPOILER)", ("Dunkirk", "")),
            ("Victorlaszlo88", "MovieBlog- 319: Chi Ha Incastrato Roger Rabbit?", ("Chi Ha Incastrato Roger Rabbit?", "")),
            ("Victorlaszlo88", "Cinema Cult: Chi ha incastrato Roger Rabbit?-  Parte 1", ("Chi ha incastrato Roger Rabbit?", "")),
            ("Victorlaszlo88", 'VENEZIA PUNK: "La Grazia" di Sorrentino- pareri a caldo', ("La Grazia", "Paolo Sorrentino" if cd.normalize_director_name("Sorrentino") == "Paolo Sorrentino" else "Sorrentino")),
            ("Victorlaszlo88", "VENEZIA PUNK: Un Bon Petit Soldat di Stéphane Brizé", ("Un Bon Petit Soldat", "Stéphane Brizé")),
            ("Mr. Marra", "CULT: “GREMLINS” con Frusciante, Dario Moccia e Victorlaszlo88 - parte 2", ("Gremlins", "")),
            ("Victorlaszlo88", "CINE CULT CON DARIO MOCCIA, FRUSCIANTE E MARRA: I SOLITI IGNOTI- Parte 2", ("I Soliti Ignoti", "")),
            ("Mr. Marra", "Recensione JOJO RABBIT - ft. NICOLE ROSSI e GIUGLIA (diretta Oscar 2020)", ("JOJO RABBIT", "")),
            ("Mr. Marra", "Recensione RED SPARROW con Jennifer Lawrence (NO SPOILER)", ("RED SPARROW", "")),
            ("Mr. Marra", 'Abbiamo Visto "POVERE CREATURE!"...', ("POVERE CREATURE!", "")),
            ("Mr. Marra", "“Gli Intoccabili” di Brian De Palma", ("Gli Intoccabili", "Brian De Palma")),
            ("Mr. Marra", "Storia di un Matrimonio | RECENSIONE", ("Storia di un Matrimonio", "")),
            ("Mr. Marra", "Un Giorno di Pioggia a New York | RECENSIONE NO SPOILER (Woody Allen)", ("Un Giorno di Pioggia a New York", "")),
            ("Mr. Marra", "PINOCCHIO di Garrone | RECENSIONE NO Spoiler", ("PINOCCHIO", "Matteo Garrone" if cd.normalize_director_name("Garrone") == "Matteo Garrone" else "Garrone")),
            ("I Criticoni", "Day 2: “Jay Kelly” di Noah BAUMBACH | Criticoni a Venezia 82", ("Jay Kelly", "Noah BAUMBACH")),
            ("Francesco Alò", '"Testa o croce?" di Rigo de Righi e Zoppis - recensione Festival Cannes 2025', ("Testa o croce?", "Rigo de Righi e Zoppis")),
        ]
        for creator, video_title, expected in cases:
            with self.subTest(creator=creator, video_title=video_title):
                self.assertEqual(mcs.extract_single_movie_from_creator_title(creator, video_title), expected)

    def test_rejects_multi_work_discussions_series_episodes_and_non_reviews(self):
        rejected = [
            ("Victorlaszlo88", "MovieBlog- 291: Recensione Star Wars (Vecchia Trilogia)"),
            ("Victorlaszlo88", "MovieBlog- 145: Recensione Una Notte da Leoni 1&2 + partecipazione a Social King"),
            ("Victorlaszlo88", "CULT CON DARIO E FRUSCIANTE: GROSSO GUAIO A CHINATOWN E... SUPER MARIO BROS.- IL FILM"),
            ("Victorlaszlo88", "Cortina Express: Recensione sociologica di un'aberrazione"),
            ("Victorlaszlo88", "VicSeries- 11: Recensione Cotto & Frullato Season Finale"),
            ("Mr. Marra", 'recensione “YOU CAN SEE EVERYTHING” di N. Fielder e “CHIARA” '),
            ("Mr. Marra", "VI CONSIGLIO 3 FILM e LI RECENSISCO con e senza spoiler (su Amazon Prime)"),
            ("Mr. Marra", "Chi è l’Oppenheimer di Nolan?#oppenheimer #nolan #recensione #mrmarra #film #cinema"),
            ("Mr. Marra", "ANORA #mrmarra #podcast #recensione #film #cinema"),
            ("Mr. Marra", "Black Mirror 5x02 “Smithereens“ | recensione"),
            ("I Criticoni", 'Cine-Deathmatch su “BALLERINA”, “F1” e Crisi dei Blockbuster | Criticoni Talk #23'),
            ("I Criticoni", "Alò vs. Frusciante su “Deadpool & Wolverine” - parte 1"),
            ("I Criticoni", "Nasce “CRITICONI”! - Alò vs. Frusciante parte 2"),
            ("Francesco Alò", '"Criticoni a Teatro - Estratto da monologo di Francesco Alò"'),
        ]
        for creator, video_title in rejected:
            with self.subTest(creator=creator, video_title=video_title):
                self.assertEqual(mcs.extract_single_movie_from_creator_title(creator, video_title), (None, ""))


class MatchingAndEnrichTests(unittest.TestCase):
    def setUp(self):
        self.items = {
            "movie:invincibile:tt0245171": {
                "imdb_id": "tt0245171",
                "category": "movie",
                "it_title": "Invincibile",
                "orig_title": "Invincible",
                "year": 2001,
                "director": "Werner Herzog",
                "recommendations": [],
            },
            "show:invincibile:tt6741278": {
                "imdb_id": "tt6741278",
                "category": "show",
                "it_title": "Invincibile",
                "orig_title": "Invincible",
                "year": 2021,
                "recommendations": [],
            },
            "movie:suspiria:tt0076786": {
                "imdb_id": "tt0076786",
                "category": "movie",
                "it_title": "Suspiria",
                "orig_title": "Suspiria",
                "year": 1977,
                "director": "Dario Argento",
                "recommendations": [],
            },
            "movie:suspiria:tt1034415": {
                "imdb_id": "tt1034415",
                "category": "movie",
                "it_title": "Suspiria",
                "orig_title": "Suspiria",
                "year": 2018,
                "director": "Luca Guadagnino",
                "recommendations": [],
            },
        }

    def test_matching_respects_category_era_and_homonyms(self):
        self.assertEqual(
            mcs.find_matching_movie_key(self.items, "Invincible", category="show"),
            "show:invincibile:tt6741278",
        )
        self.assertEqual(
            mcs.find_matching_movie_key(self.items, "Invincible", category="movie"),
            "movie:invincibile:tt0245171",
        )
        # Omonimi distanti senza anno né regista: non indovinare alla cieca
        self.assertIsNone(mcs.find_matching_movie_key(self.items, "Suspiria", category="movie"))
        self.assertEqual(
            mcs.find_matching_movie_key(self.items, "Suspiria", category="movie", is_classic=True),
            "movie:suspiria:tt0076786",
        )
        self.assertEqual(
            mcs.find_matching_movie_key(self.items, "Suspiria", target_year=2018, category="movie"),
            "movie:suspiria:tt1034415",
        )

    def test_enrich_movie_imdb_fallback_and_promo_banner_guard(self):
        class FakeResp:
            def __init__(self, payload):
                self.status_code = 200
                self._payload = payload

            def json(self):
                return self._payload

        def fake_get(url, **_kwargs):
            return FakeResp(
                {
                    "d": [
                        {"id": "/family-entertainment-guide/", "l": "Holiday Watch Guide", "y": None, "qid": None},
                        {
                            "id": "tt0087363",
                            "l": "Gremlins",
                            "y": 1984,
                            "qid": "movie",
                            "s": "Joe Dante, Zach Galligan",
                            "i": {"imageUrl": "https://m.media-amazon.com/images/M/MV5B._V1_.jpg"},
                        },
                    ]
                }
            )

        with (
            patch.object(cd, "resolve_imdb_via_wikipedia_wikidata", return_value=None),
            patch.object(cd.requests, "get", side_effect=fake_get),
        ):
            out = cd.enrich_movie(
                {"raw_title": "Gremlins", "category": "movie", "strict_category": True, "is_classic": True},
                {},
                {},
                check_ch=False,
            )
        self.assertEqual(out["imdb_id"], "tt0087363")
        self.assertEqual(out["orig_title"], "Gremlins")
        self.assertEqual(out["year"], 1984)


class VerdictStateMachineTests(unittest.TestCase):
    def test_blocked_transcript_falls_back_to_gemini_video_slice(self):
        calls = []

        def fake_gemini(parts, api_key, has_video=False):
            calls.append((parts, api_key, has_video))
            return {
                "verdict": "positive",
                "work_title": "Coyote vs. Acme",
                "original_title": "Coyote vs. Acme",
                "year": 2026,
                "director": "Dave Green",
                "kind": "movie",
                "evidence": "Gran bel film divertente",
            }, ""

        with patch.object(vv, "_gemini", side_effect=fake_gemini):
            res = vv.judge(
                "aj3neiOnda4",
                '"Coyote vs. Acme" di Dave Green - recensione',
                "Francesco Alò",
                api_key="test-key",
                transcript_fn=lambda _v: ("", "blocked"),
                facts_fn=lambda _v: {"published": "2026-08-29", "length_seconds": 600},
            )
        self.assertEqual(res["verdict"], "positive")
        self.assertEqual(res["source"], "gemini:video")
        self.assertEqual(len(calls), 1)
        parts, _, has_video = calls[0]
        self.assertTrue(has_video)
        self.assertEqual(parts[0]["fileData"]["mimeType"], "video/mp4")
        self.assertEqual(parts[0]["videoMetadata"]["startOffset"], "330s")

    def test_local_llm_used_without_api_key_when_transcript_available(self):
        fake_out = {
            "verdict": "mixed",
            "work_title": "Dumbo",
            "original_title": "Dumbo",
            "year": 2019,
            "director": "Tim Burton",
            "kind": "movie",
            "evidence": "Giudizio tiepido senza entusiasmo",
        }
        with patch.object(vv, "_local_llm_judge", return_value=(fake_out, "")):
            res = vv.judge(
                "_KBrcAXB_2o",
                "MovieBlog- 662: recensione Dumbo",
                "Victorlaszlo88",
                api_key="",
                transcript_fn=lambda _v: ("testo recensione completo", "ok"),
                facts_fn=lambda _v: {"published": "2019-03-28", "length_seconds": 620},
                use_local_llm=True,
            )
        self.assertEqual(res["verdict"], "mixed")
        self.assertEqual(res["source"], "local:qwen2.5-3b")
        self.assertFalse(vv.is_recommended(res))

    def test_missing_key_stays_pending_and_retries_until_max_attempts(self):
        res = vv.judge(
            "vid123",
            "MovieBlog- 999: Recensione Test",
            "Victorlaszlo88",
            api_key="",
            transcript_fn=lambda _v: ("", "blocked"),
            facts_fn=lambda _v: {"published": "2026-01-10", "length_seconds": 500},
            use_local_llm=False,
        )
        self.assertIsNone(res["verdict"])

        verdicts_map = {}
        processed = set()
        meta = {"title": "MovieBlog- 999: Recensione Test", "verdict_record": res, "verdict_pending": True}
        for attempt in range(1, vv.MAX_ATTEMPTS):
            ok = mcs.record_verdict_outcome(verdicts_map, processed, "vid123", meta)
            self.assertFalse(ok)
            self.assertNotIn("vid123", processed)
            self.assertEqual(verdicts_map["vid123"]["status"], "pending")
            self.assertEqual(verdicts_map["vid123"]["attempts"], attempt)

        ok = mcs.record_verdict_outcome(verdicts_map, processed, "vid123", meta)
        self.assertFalse(ok)
        self.assertIn("vid123", processed)
        self.assertEqual(verdicts_map["vid123"]["status"], "gave_up")

    def test_frusciante_single_review_uses_ai_judge_not_fan_comments(self):
        fake_meta = {
            "video_id": "fru1",
            "title": "Patreon: Brutto Film (2024) di Regista X - Minirece",
            "author": "Federico Frusciante",
            "description": "Lista dei film citati:\nBrutto Film (2024)",
            "comment_token": "tok_ignored",
            "length_seconds": 420,
            "inferred_year": 2024,
            "max_video_year": 2024,
            "is_classic": False,
            "category": "movie",
            "format": "single_review",
        }
        with patch.object(cd, "get_video_metadata", return_value=fake_meta):
            vid, cr, meta_out, items = ds.process_candidate_video(
                {"video_id": "fru1", "creator": "Federico Frusciante"},
                judge_fn=lambda _v, _t, _c: {
                    "at": "2026-12-28T00:00:00Z",
                    "published": "2024-11-02",
                    "verdict": "negative",
                    "kind": "movie",
                    "source": "gemini:transcript",
                    "evidence": "Stroncatura netta",
                },
            )
        self.assertEqual(items, [])
        self.assertEqual(meta_out["verdict_record"]["status"], "rejected_negative")


if __name__ == "__main__":
    unittest.main()
