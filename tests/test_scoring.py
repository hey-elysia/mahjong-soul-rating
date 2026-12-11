import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from mahjong_rating import Game
from rating_local import LOCAL_MODEL, import_full_replays, score_replay
from rating_review import apply_report
from rating_sources import read_json, write_json

FIXTURES = Path(__file__).with_name("fixtures")
UUID = "260101-abcdef12-0000-0000-0000-000000000001"


class ReplayScoringTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Match the application's resolved cache root when Windows TEMP uses a short path.
        self.root = Path(temporary.name).resolve()
        self.game = Game(UUID, 12, 1700000000, 0, None, 25000, "")
        self.state = {"uid": 101, "nickname": "Fixture", "known_scores": {UUID: [25000] * 4}}
        self.review = read_json(FIXTURES / "review.json")

    def test_import_then_score_using_cached_review(self):
        source = dict(read_json(FIXTURES / "replay.json"), _target_actor=2, _rating_meta={"uid": 999})
        incoming = self.root / "incoming.json"
        write_json(incoming, source)
        cache = self.root / "cache"
        cache.mkdir()
        notices = []
        import_full_replays([incoming], [self.game], self.state, cache, notices.append)
        replay = cache / f"{UUID}.json"
        imported = read_json(replay)
        self.assertNotIn("_rating_meta", imported)
        self.assertEqual(imported["_target_actor"], 0)
        original = replay.read_bytes()
        write_json(incoming, source | {"sc": [10000, 0, 30000, 0, 30000, 0, 30000, 0]})
        import_full_replays([incoming], [self.game], self.state, cache, notices.append)
        self.assertEqual(replay.read_bytes(), original)
        self.assertIn("已有完整牌谱缓存", notices[-1])
        reviews = self.root / "reviews"
        reviews.mkdir()
        write_json(reviews / replay.name, self.review)
        result = score_replay(lambda: self.fail("Cached scoring started an engine"), replay, self.game,
                              self.state, reviews, cache_only=True, reanalyze=False)
        self.assertIn("本地缓存", result)
        self.assertEqual((self.game.rating, self.game.accordance, self.game.accordance_detail), (87.3, .25, "1/4"))
        self.assertEqual((self.game.bad5, self.game.bad10, self.game.reviewed), (1, 2, 4))

    def test_invalid_imports_leave_no_cache(self):
        replay = read_json(FIXTURES / "replay.json")
        for payload in (
            "{",
            json.dumps(replay | {"log": []}),
            json.dumps(replay | {"ref": "260101-abcdef12-0000-0000-0000-000000000099"}),
            json.dumps(replay | {"name": ["Demo B", "Fixture", "Demo C", "Demo D"]}),
            json.dumps(replay | {"sc": [25000, 0, 26000, 0, 24000, 0, 25000, 0]}),
        ):
            with self.subTest(payload=payload[:32]):
                request = self.root / "incoming.json"
                request.write_text(payload, encoding="utf-8")
                notices = []
                import_full_replays([request], [self.game], self.state, self.root, notices.append)
                self.assertIn("导入失败", notices[-1])
                self.assertFalse((self.root / f"{UUID}.json").exists())

    def test_reject_wrong_model_wrong_seat_and_invalid_decisions(self):
        review = self.review["review"]
        for invalid in (
            self.review | {"player_id": 1},
            self.review | {"review": review | {"model_tag": "4.1b"}},
            self.review | {"review": review | {"rating": float("nan")}},
            self.review | {"review": review | {"total_matches": 2}},
        ):
            with self.subTest(player=invalid["player_id"], review=invalid["review"].get("model_tag")):
                with self.assertRaises(ValueError):
                    apply_report(self.game, invalid, LOCAL_MODEL, require_decisions=True)
                self.assertIsNone(self.game.rating)
                self.assertIsNone(self.game.bad5)
