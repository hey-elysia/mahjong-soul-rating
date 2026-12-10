import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from rating_sources import Koromo, NoRedirect, replay_link
from urllib.request import Request


class SourceValidationTests(TestCase):
    def test_invalid_credential_fields_are_rejected_before_use(self):
        with TemporaryDirectory() as folder:
            status = Path(folder) / "cooldown.json"
            for credential in (("Cookie", "", "fixture"), ("Authorization", "Bearer", "fixture\r\nother"),
                               ("X-API-Key", "", "fictional\tvalue")):
                with self.subTest(header=credential[0]), self.assertRaises(ValueError):
                    Koromo([12], status, credential, lambda: False, lambda _: None)
            self.assertFalse(status.exists())

    def test_refuse_cross_host_redirect(self):
        request = Request("https://5-data.amae-koromo.com/api/v2/example",
                          headers={"Authorization": "Bearer fixture"})
        self.assertIsNone(NoRedirect().redirect_request(request, None, 302, "Found", {},
                                                        "https://example.invalid/"))

    def test_share_link_requires_matching_viewpoint(self):
        with self.assertRaises(ValueError):
            replay_link("https://game.maj-soul.com/1/?paipu=260101-abcdef12-0000-0000-0000-000000000001_a1",
                        101)
