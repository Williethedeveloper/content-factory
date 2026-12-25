import datetime as dt
import tempfile
import unittest
import zipfile
from pathlib import Path
from comic_pipeline import (
    HEADERS, parse_queue, select_today, select_preview, pending_platforms, validate_manifest,
    unpack_assets, publish_one_platform,
)


def row(n=1, date="2026-12-26", approval="Approved", **overrides):
    f = dict.fromkeys(HEADERS, "")
    f.update(Episode_ID=f"CGD-{n:03d}", Saturday_Date=date, Title="Test",
             Approval_Status=approval, Asset_Pack_Drive_ID="fake_drive_id_123",
             Slide_Count="4", LinkedIn_Caption="LinkedIn caption",
             Instagram_Caption="Instagram caption", LinkedIn_Status="Pending",
             Instagram_Status="Pending")
    f.update(overrides)
    return [f[key] for key in HEADERS]


class FakeWS:
    def __init__(self):
        self.writes = []

    def batch_update(self, changes, value_input_option):
        self.writes.append(changes)


class ComicQueueTests(unittest.TestCase):
    def test_due_exact_saturday(self):
        episodes = parse_queue([list(HEADERS), row(), row(2, "2027-01-02")])
        self.assertEqual(select_today(episodes, dt.date(2026,12,26)).id, "CGD-001")
        self.assertIsNone(select_today(episodes, dt.date(2026,12,27)))
        self.assertIsNone(select_today(episodes, dt.date(2027,1,9)))

    def test_preview_can_check_future_artwork_but_not_publish(self):
        eps = parse_queue([list(HEADERS), row(approval="Artwork ready"), row(2,"2027-01-02")])
        self.assertIsNone(select_today(eps, dt.date(2026,12,23)))
        self.assertEqual(select_preview(eps, dt.date(2026,12,23)).id, "CGD-001")

    def test_no_duplicates(self):
        with self.assertRaises(ValueError):
            parse_queue([list(HEADERS), row(), row(1, "2027-01-02")])
        with self.assertRaises(ValueError):
            parse_queue([list(HEADERS), row(), row(2)])

    def test_wrong_day_rejected(self):
        with self.assertRaises(ValueError):
            parse_queue([list(HEADERS), row(date="2026-12-25")])

    def test_not_approved(self):
        for approval in ("Concept", "Draft", "Artwork ready", "Hold"):
            ep = parse_queue([list(HEADERS), row(approval=approval)])[0]
            self.assertEqual(pending_platforms(ep), [])

    def test_partial_success_idempotent(self):
        ep = parse_queue([list(HEADERS), row(LinkedIn_Status="Published", LinkedIn_Post_ID="urn:li:post:1")])[0]
        self.assertEqual(pending_platforms(ep), ["Instagram"])

    def test_uncertain_not_retried(self):
        ep = parse_queue([list(HEADERS), row(LinkedIn_Status="Publishing", Instagram_Status="Needs review")])[0]
        self.assertEqual(pending_platforms(ep), [])

    def test_inconsistent_state_rejected(self):
        with self.assertRaises(ValueError):
            parse_queue([list(HEADERS), row(LinkedIn_Post_ID="existing_id")])

    def test_valid_manifest(self):
        ep = parse_queue([list(HEADERS), row()])[0]
        self.assertEqual(validate_manifest(ep), 4)
        ep = parse_queue([list(HEADERS), row(Slide_Count="8")])[0]
        with self.assertRaises(ValueError):
            validate_manifest(ep)

    def test_asset_pack_paths_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            zip_path = p / "bundle.zip"
            with zipfile.ZipFile(zip_path, "w") as z:
                z.writestr("carousel.pdf", b"%PDF-test")
                for i in range(4,0,-1):
                    z.writestr(f"slide_{i:02d}.jpg", b"\xff\xd8\xfftest")
            pdf, slides = unpack_assets(zip_path, p, 4)
            self.assertEqual(pdf.name, "carousel.pdf")
            self.assertEqual([s.name for s in slides], [f"slide_{i:02d}.jpg" for i in range(1,5)])
            with zipfile.ZipFile(zip_path,"a") as z:
                z.writestr("../outside.txt", "unsafe")
            with self.assertRaises(ValueError):
                unpack_assets(zip_path, p, 4)

    def test_claim_before_success(self):
        ep = parse_queue([list(HEADERS), row()])[0]
        ws = FakeWS()
        def dispatch(*args):
            self.assertEqual(ws.writes[0][0]["values"], [["Publishing"]])
            return {"status": "published", "post_id": "post-123"}
        self.assertTrue(publish_one_platform(ws,ep,"LinkedIn",None,[],reread=lambda *_:ep,dispatch=dispatch))
        self.assertEqual(ws.writes[-1][0]["values"], [["Published"]])
        self.assertEqual(ws.writes[-1][1]["values"], [["post-123"]])

    def test_failure_needs_review(self):
        ep = parse_queue([list(HEADERS), row()])[0]
        ws = FakeWS()
        self.assertFalse(publish_one_platform(ws,ep,"Instagram",None,[],reread=lambda *_:ep,
            dispatch=lambda *_:{"status":"error"}))
        self.assertEqual(ws.writes[-1][0]["values"], [["Needs review"]])

    def test_already_published_not_dispatched(self):
        ep = parse_queue([list(HEADERS), row(LinkedIn_Status="Published",LinkedIn_Post_ID="post-1")])[0]
        ws = FakeWS()
        def should_not_call(*_):
            self.fail("Previously published platform dispatched")
        self.assertFalse(publish_one_platform(ws,ep,"LinkedIn",None,[],reread=lambda *_:ep,dispatch=should_not_call))
        self.assertEqual(ws.writes, [])



class ComicDriveAuthTests(unittest.TestCase):
    def test_service_account_readonly_even_when_personal_oauth_is_set(self):
        import os
        import sys
        import types
        from unittest.mock import Mock, patch
        from comic_pipeline import _get_comic_drive_service

        credentials_module = types.ModuleType("google.oauth2.service_account")
        credentials_module.Credentials = Mock()
        discovery_module = types.ModuleType("googleapiclient.discovery")
        discovery_module.build = Mock()
        modules = {
            "google": types.ModuleType("google"),
            "google.oauth2": types.ModuleType("google.oauth2"),
            "google.oauth2.service_account": credentials_module,
            "googleapiclient": types.ModuleType("googleapiclient"),
            "googleapiclient.discovery": discovery_module,
        }
        with tempfile.TemporaryDirectory() as tmp:
            credential_path = Path(tmp) / "service-account.json"
            credential_path.touch()
            with patch.dict(sys.modules, modules), patch.dict(os.environ, {
                "GOOGLE_SERVICE_ACCOUNT_JSON": str(credential_path),
                "GOOGLE_OAUTH_CLIENT_ID": "unused",
                "GOOGLE_OAUTH_CLIENT_SECRET": "unused",
                "GOOGLE_OAUTH_REFRESH_TOKEN": "unused",
            }):
                result = _get_comic_drive_service()
            credentials_module.Credentials.from_service_account_file.assert_called_once_with(
                str(credential_path), scopes=["https://www.googleapis.com/auth/drive.readonly"]
            )
            discovery_module.build.assert_called_once_with(
                "drive", "v3", credentials=credentials_module.Credentials.from_service_account_file.return_value,
                cache_discovery=False,
            )
            self.assertIs(result, discovery_module.build.return_value)


if __name__ == "__main__":
    unittest.main()
