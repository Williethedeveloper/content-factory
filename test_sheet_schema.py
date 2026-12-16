import unittest
from unittest.mock import patch
from types import SimpleNamespace
import sheets_sync as sync
from prompts import build_generation_prompt

QUEUE_HEADERS = ["Seed_ID", "Date_Added", "Pillar", "Raw_Idea_or_Link", "Core_Thesis_Angle", "Status", "Target_Week", "Output_Folder"]
STAGING_HEADERS = ["Asset_ID", "Seed_ID", "Target_Week", "Pillar", "Hook_Title", "LinkedIn_Post_Draft", "Carousel_PDF_Path", "Instagram_Caption", "X_Thread_Draft", "Video_Script_Path", "Approval_Status", "Publish_Date"]

class FakeSheet:
    def __init__(self, rows):
        self.rows = [list(row) for row in rows]
    def get_all_values(self):
        return [list(row) for row in self.rows]
    def update_cell(self, row, col, value):
        while len(self.rows) < row:
            self.rows.append([])
        self.rows[row-1] += [""] * max(0, col-len(self.rows[row-1]))
        self.rows[row-1][col-1] = value
    def update(self, values, range_name, **kwargs):
        row = int(range_name[1:])
        for i, vals in enumerate(values):
            for col, value in enumerate(vals, 1):
                self.update_cell(row+i, col, value)
    def append_rows(self, rows, **kwargs):
        self.rows.extend(rows)

class SheetSchemaTests(unittest.TestCase):
    def setUp(self):
        self.queue = FakeSheet([QUEUE_HEADERS,
            ["SEED-001", "", "AI + Geosciences", "Physics-constrained models", "Ground AI in physics", "Published", "2026-W51"],
            ["SEED-002", "", "Applied AI Engineering", "Efficient prototypes", "Preprocess first", "Queued", "2026-W51"],
            ["SEED-003", "", "Personal Development", "Managing competing deadlines", "Protect focus", "Scripted", "2026-W51"]])
        self.staging = FakeSheet([["Total Assets", "Needs Review", "Approved", "Published"],
            ["0", "0", "0", "0"], [], [], STAGING_HEADERS, ["", "", "", "", "", "", "", "", "", "", "", "2026-12-15"]])
        self.sheet = SimpleNamespace(worksheet=lambda name: {"Topic_Queue": self.queue, "Staging_Review_Hub": self.staging}[name])
        self.mock = patch.object(sync, "_open_spreadsheet", return_value=self.sheet)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def test_real_queue_headers_are_in_prompt(self):
        seed, = sync.fetch_queued_seeds()
        self.assertEqual(seed["seed_id"], "SEED-002")
        prompt = build_generation_prompt(seed)
        self.assertIn("Raw Idea / Observation: Efficient prototypes", prompt)
        self.assertIn("Core Thesis Angle: Preprocess first", prompt)
        snapshot = sync.get_topic_queue_snapshot()
        self.assertIn("Physics-constrained models", snapshot["existing_topics"])
        self.assertEqual(snapshot["scripted_count"], 1)

    def test_blank_topic_fails_closed(self):
        self.queue.rows[2][3] = ""
        with self.assertRaisesRegex(RuntimeError, "no topic"):
            sync.fetch_queued_seeds()
        with self.assertRaisesRegex(ValueError, "no topic"):
            build_generation_prompt({"seed_id": "SEED-EMPTY"})

    def test_brainstorm_writes_actual_sheet_columns(self):
        sync.append_scripted_seeds([{"pillar": "Personal Development", "topic": "Feedback loops", "angle": "Teach to learn"}])
        row = self.queue.rows[-1]
        self.assertEqual(row[3:6], ["Feedback loops", "Teach to learn", "Scripted"])

    def test_staging_dashboard_and_status(self):
        seed, = sync.fetch_queued_seeds()
        pack = SimpleNamespace(hook_title="Efficient AI", linkedin_post="Post", instagram_caption="Caption", x_thread=["Tweet"])
        result = sync.push_generated_asset(seed, pack, {"pdf_path":"local.pdf"}, {"pdf_view_url":"https://example.com/file", "slide_direct_urls":["https://example.com/slide"]})
        self.assertEqual(result, "ASSET-001")
        self.assertEqual(self.staging.rows[0][0], "Total Assets")
        self.assertEqual(self.staging.rows[4][12], "Slide_Direct_URLs")
        row = self.staging.rows[6]
        self.assertEqual(row[:2], ["ASSET-001", "SEED-002"])
        self.assertEqual(row[5:7], ["Post", "https://example.com/file"])
        self.assertEqual(row[10], "Needs Review")
        self.assertEqual(self.queue.rows[2][5], "Generated")
        self.assertEqual(sync.get_last_staged_pillar(), "Applied AI Engineering")
        self.staging.update_cell(7, 11, "Approved")
        approved, = sync.fetch_approved_staging_rows()
        self.assertEqual(approved["row_idx"], 7)
        self.assertEqual(approved["linkedin_post"], "Post")
        self.assertEqual(approved["x_thread"], ["Tweet"])
        self.assertEqual(approved["slide_direct_urls"], ["https://example.com/slide"])
        sync.mark_staging_row_published(7)
        self.assertEqual(sync.fetch_approved_staging_rows(), [])
        self.assertEqual(self.staging.rows[6][10], "Published")
        self.assertTrue(self.staging.rows[6][11])

    def test_rotation_when_previous_pillar_not_in_candidates(self):
        buckets = {"AI + Geosciences": [1], "Personal Development":[2], "Whole-Self Identity":[3]}
        self.assertEqual(sync._ordered_candidate_pillars(buckets,"Applied AI Engineering"), ["Personal Development", "Whole-Self Identity", "AI + Geosciences"])

if __name__ == "__main__":
    unittest.main()
