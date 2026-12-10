import json
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from mahjong_rating import Game
from rating_local import LOCAL_MODEL
from rating_paths import cache_child
from rating_sources import write_json
from rating_workflow import CheckpointError, load_checkpoint


class CheckpointTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.path = self.folder / "results.json"
        self.game = asdict(Game("260101-abcdef12-0000-0000-0000-000000000001", 9, 1, None, 1, 25000, ""))
        self.state = dict(nickname="Fixture", model=LOCAL_MODEL, uid=1, wanted=50, modes=[9], games=[self.game])

    def test_load_partial_legacy_task_without_seat(self):
        write_json(self.path, self.state)
        state, games = load_checkpoint(self.folder, LOCAL_MODEL)
        self.assertEqual(state, self.state)
        self.assertEqual(asdict(games[0]), self.game)

    def test_reject_noncanonical_identifiers(self):
        for invalid_uuid in ("../invalid", "invalid", "", None):
            with self.subTest(invalid_uuid=invalid_uuid):
                self.game["uuid"] = invalid_uuid
                write_json(self.path, self.state)
                with self.assertRaises(CheckpointError):
                    load_checkpoint(self.folder, LOCAL_MODEL)

    def test_reject_duplicate_games_room_mismatch_and_invalid_seat(self):
        for change in (dict(uuid=self.game["uuid"].upper()), dict(mode_id=16), dict(seat=4), dict(seat=True)):
            with self.subTest(change=change):
                game = self.game | change
                rows = [self.game, game] if "uuid" in change else [game]
                write_json(self.path, self.state | {"games": rows})
                with self.assertRaises(CheckpointError):
                    load_checkpoint(self.folder, LOCAL_MODEL)

    def test_refuse_cache_path_outside_root(self):
        with self.assertRaises(ValueError):
            cache_child(self.folder.resolve(), "child", "..", "..", "outside.json")

    def test_failed_atomic_replace_preserves_previous_file(self):
        write_json(self.path, self.state)
        with patch("rating_sources.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                write_json(self.path, self.state | {"wanted": 1})
        self.assertEqual(json.loads(self.path.read_bytes()), self.state)
        self.assertEqual(list(self.folder.iterdir()), [self.path])
