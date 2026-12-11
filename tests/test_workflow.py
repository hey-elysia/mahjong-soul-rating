"""Offline verification of the packaged official-history workflow."""

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import rating_local as local
from rating_sources import read_json, write_json


def record(index, *, mode=9, players=4):
    return {"uuid": f"260101-00000000-0000-0000-0000-{index:012d}", "mode": mode,
            "players": players, "start_time": index, "seat": 0, "rank": 1,
            "score": 30000, "pt_delta": 90}


class FixtureEngine:
    def __init__(self, rows, *, uid=101, code=None):
        self.rows = rows
        self.uid = uid
        self.code = code
        self.requests = []
        self.downloads = []

    def open_session(self, _login):
        return {"uid": self.uid, "nickname": "Fixture", "region": "CN", "observed_at": 4, "level4": {}}

    def request(self, args):
        self.requests.append(args)
        start = args["list_start"]
        page = self.rows[start:start + 2]
        return {"rows": page, "received": len(page), "total": len(self.rows)}

    def fetch(self, game, path, uid, _login, *, batch):
        self.downloads.append(game.uuid)
        if self.code:
            raise local.ReplayFetchError("fixture access failure", provider="雀魂国服", stage="雀魂 fetchGameRecord",
                                         code=self.code, retry_at=120)
        write_json(path, {"name": ["Fixture", "B", "C", "D"], "ref": game.uuid,
                          "_target_actor": 0, "_rating_meta": {"uuid": game.uuid, "uid": uid, "mode": 9, "seat": 0},
                          "log": [[None] * 16 + [["流局"]]], "sc": [30000, 0, 25000, 0, 24000, 0, 21000, 0]})


def substitute_review(_engine, raw, game, state, reviews, **_):
    local.validate_replay(read_json(raw), game, state)
    report = reviews / raw.name
    if not report.exists():
        write_json(report, {"verified_fixture": True})
    game.rating = 88.8
    game.accordance = .75
    game.reviewed = 100
    game.bad5, game.bad10 = 5, 10
    return " · fixture"


class WorkflowTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Match the application's resolved cache root when Windows TEMP uses a short path.
        self.root = Path(temporary.name).resolve()
        self.status = self.root / "status.json"
        patches = (patch.object(local, "LOCAL_OUTPUTS", self.root / local.LOCAL_MODEL),
                   patch.object(local, "NATIVE_FETCH_STATUS", self.root / "cooldown.json"),
                   patch("rating_workflow.export"), patch.object(local, "score_replay", substitute_review))
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def run_fixture(self, engine, *, resume=None, expected_uid=None, paused=lambda: False):
        write_json(self.status, {"stage": "fixture"})
        args = argparse.Namespace(mode=["金"], games=2, out=resume, resume=bool(resume), history_only=False,
                                  no_show=True, official_status=self.status, expected_uid=expected_uid,
                                  majsoul_login=("qa_email_not_for_disk@example.invalid", "qa_password_not_for_disk"))
        code = local.run_job(args, lambda *_: None, lambda *_: None, paused, None, lambda: engine)
        for file in self.root.rglob("*.json"):
            self.assertNotIn("not_for_disk", file.read_text(encoding="utf-8"))
        path = Path(read_json(self.status)["folder"])
        return code, path, read_json(path / "results.json"), read_json(path / "replay_progress.json")

    def test_scope_deduplication_and_reuse(self):
        rows = [record(2), record(12, mode=8), record(8), record(2), record(13, players=3)]
        initial = FixtureEngine(rows)
        _, folder, state, _ = self.run_fixture(initial)
        self.assertEqual([g["start_time"] for g in state["games"]], [8, 2])
        self.assertEqual(len(initial.downloads), 2)
        self.assertEqual(len(initial.requests), 3)
        same = FixtureEngine(list(reversed(rows)))
        self.assertEqual(self.run_fixture(same)[1], folder)
        self.assertEqual(same.downloads, [])
        changed = FixtureEngine([record(2), record(8), record(9)])
        _, new_folder, state, _ = self.run_fixture(changed)
        self.assertNotEqual(new_folder, folder)
        self.assertEqual(changed.downloads, [record(9)["uuid"]])
        self.assertTrue(all(game["rating"] is not None for game in state["games"]))

    def test_mismatch_before_listing_or_resuming(self):
        wrong = FixtureEngine([record(1)], uid=999)
        with self.assertRaisesRegex(local.ReplayFetchError, "核对"):
            self.run_fixture(wrong, expected_uid=101)
        _, folder, before, _ = self.run_fixture(FixtureEngine([record(1), record(2)]))
        with self.assertRaises(local.ReplayFetchError):
            self.run_fixture(wrong, resume=folder)
        self.assertEqual(wrong.requests + wrong.downloads, [])
        self.assertEqual(read_json(folder / "results.json"), before)

    def test_access_errors_stop_new_requests_and_keep_checkpoint(self):
        for code in (1002, 429, 540, 1204):
            with self.subTest(code=code):
                limited = FixtureEngine([record(1), record(2)], code=code)
                _, folder, state, stage = self.run_fixture(limited)
                self.assertEqual(limited.downloads, [record(2)["uuid"]])
                self.assertEqual(stage["blocker"]["code"], code)
                self.assertEqual(len(state["games"]), 2)
                self.assertTrue(folder.is_dir())
        with patch.object(local.time, "time", return_value=100):
            local.native_pause("fixture", "fetch", 429, "60")
            with self.assertRaises(local.ReplayFetchError) as blocked:
                local.check_fetch_cooldown(local.NATIVE_FETCH_STATUS, "雀魂国服")
            self.assertEqual(blocked.exception.retry_at, 160)

    def test_resume_skips_scored_and_preserves_original_sample(self):
        first = FixtureEngine([record(1), record(2)])
        _, folder, initial, _ = self.run_fixture(first, paused=lambda: bool(list(local.LOCAL_OUTPUTS.rglob("*.pending.json")))
                                               or len(list(local.LOCAL_OUTPUTS.rglob("逐局检讨/*/*.json"))) >= 1)
        self.assertEqual(sum(g["rating"] is not None for g in initial["games"]), 1)
        resume = FixtureEngine([record(8)])
        _, same, state, _ = self.run_fixture(resume, resume=folder)
        self.assertEqual(same, folder)
        self.assertEqual(resume.requests, [])
        self.assertEqual(resume.downloads, [record(1)["uuid"]])
        self.assertTrue(all(game["rating"] is not None for game in state["games"]))

    def test_first_review_failure_preserves_replay_without_fetching_next(self):
        engine = FixtureEngine([record(1), record(2)])
        with patch.object(local, "score_replay", side_effect=ValueError("fixture scorer failure")):
            code, _, _, stage = self.run_fixture(engine)
        self.assertEqual(code, 2)
        self.assertEqual(engine.downloads, [record(2)["uuid"]])
        self.assertEqual(stage["complete"], engine.downloads)
        self.assertEqual(stage["blocker"]["stage"], "首份新牌谱评分")

    def test_resume_requires_current_bridge_selection(self):
        engine = FixtureEngine([record(1)])
        _, folder, saved, _ = self.run_fixture(engine)
        saved["replay_transport"] = "bridge"
        saved["games"][0]["rating"] = None
        write_json(folder / "results.json", saved)
        args = argparse.Namespace(out=folder, resume=True, history_only=False, no_show=True)
        unused = FixtureEngine([])
        with patch.object(local, "LOCAL_OUTPUTS", self.root / "empty-local-cache"), \
                patch.object(local, "saved_replay", return_value=None):
            self.assertEqual(local.run_job(args, lambda *_: None, lambda *_: None, lambda: False,
                                           None, lambda: unused), 2)
        self.assertEqual(unused.downloads, [])


if __name__ == "__main__":
    main()
