import csv
import sys
import warnings
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from mahjong_rating import Game
from rating_export import export_comprehensive
from rating_local import LOCAL_MODEL
from rating_sources import read_json


class ReportTests(TestCase):
    def test_exports_and_coverage(self):
        state = {"uid": 101, "nickname": "=Fixture", "modes": [12], "model": LOCAL_MODEL,
                 "source": "Synthetic fixture", "wanted": 3}
        games = [
            Game("260101-abcdef12-0000-0000-0000-000000000001", 12, 1700000000,
                 0, 1, 40000, "=Fixture", pt_delta=25, rating=80, accordance=.25,
                 accordance_detail="1/4", bad5=1, bad10=2, reviewed=4, error="=Fixture"),
            Game("260101-abcdef12-0000-0000-0000-000000000002", 12, 1700000100,
                 1, 2, 30000, " \t+Fixture", pt_delta=-7, rating=90, accordance=.75,
                 accordance_detail="15/20", bad5=2, bad10=4, reviewed=20),
            Game("260101-abcdef12-0000-0000-0000-000000000003", 12, 1700000200,
                 2, 3, 20000, "", error="\tFixture"),
        ]
        with TemporaryDirectory() as temporary, warnings.catch_warnings():
            # Font availability varies between Windows runners. Check format, not glyph shape.
            warnings.filterwarnings("ignore", message=r"Glyph \d+ .* missing from font")
            folder = Path(temporary).resolve()
            with patch("rating_workflow.OUTPUTS", folder), patch("rating_report.load_metadata", return_value={}):
                image = export_comprehensive(folder, state, games, svg=True)
            self.assertEqual(image.name, "综合_101.png")
            self.assertTrue(image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertIn("<svg", image.with_suffix(".svg").read_text(encoding="utf-8"))
            self.assertTrue((folder / "综合_101_说明.md").is_file())
            report = read_json(image.with_suffix(".json"))
            overview = report["overview"]
            self.assertEqual((overview["matches"], overview["scored"], overview["pt_count"]), (3, 2, 2))
            self.assertEqual((overview["rating"], overview["agreement"], overview["pt_total_known"]), (85, .5, 18))
            self.assertEqual((overview["decision_count"], overview["bad_move_decisions"]), (24, 24))
            self.assertEqual((overview["bad5_rate"], overview["bad10_rate"]), (3/24, 6/24))
            self.assertIsNone(report["games"][2]["pt_delta"])

            with image.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([row["评分状态"] for row in rows], ["已评分", "已评分", "'\tFixture"])
            self.assertEqual([row["牌谱链接"] for row in rows], ["'=Fixture", "' \t+Fixture", ""])
            self.assertEqual(rows[2]["PT 变化"], "")
            self.assertEqual(rows[1]["PT 变化"], "-7")

            workbook = load_workbook(image.with_suffix(".xlsx"), read_only=True)
            try:
                summary = workbook["摘要"]["C5"]
                self.assertEqual((summary.value, summary.data_type), ("=Fixture", "s"))
                detail = workbook["逐场"]
                self.assertEqual(detail.cell(7, 8).value, -7)
                self.assertIsNone(detail.cell(8, 8).value)
                self.assertEqual(detail.cell(8, 11).data_type, "s")
            finally:
                workbook.close()
