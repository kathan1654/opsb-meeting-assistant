"""Unit tests for source filtering, chunking, timestamp parsing, and the grounding gate."""
import unittest

from ingestion.chunk_embed import chunk_utterances
from ingestion.discover import is_opsb_title, parse_iso_duration
from ingestion.transcribe import parse_ts
from server import ground_answer
from assistant.agent import REFUSAL


class TestDiscoveryFilters(unittest.TestCase):
    def test_opsb_titles_match(self):
        self.assertTrue(is_opsb_title("Ottawa Police Services Board - January 27, 2025"))
        self.assertTrue(is_opsb_title("Ottawa Police Service Board - Finance and Audit Committee"))
        self.assertTrue(is_opsb_title("Commission de services policiers d'Ottawa"))

    def test_non_opsb_titles_rejected(self):
        self.assertFalse(is_opsb_title("Ottawa City Council - February 12, 2025"))
        self.assertFalse(is_opsb_title("Transit Commission - March 2025"))
        self.assertFalse(is_opsb_title("Planning and Housing Committee"))

    def test_iso_duration(self):
        self.assertEqual(parse_iso_duration("PT2H35M10S"), 2 * 3600 + 35 * 60 + 10)
        self.assertEqual(parse_iso_duration("PT45M"), 45 * 60)
        self.assertEqual(parse_iso_duration("invalid"), 0)


class TestTimestampsAndChunking(unittest.TestCase):
    def test_parse_ts(self):
        self.assertEqual(parse_ts("12:34"), 754)
        self.assertEqual(parse_ts("1:02:03"), 3723)
        self.assertEqual(parse_ts("95"), 95)

    def test_chunk_utterances(self):
        video = {
            "video_id": "abc123",
            "title": "Ottawa Police Services Board - Jan 2025",
            "meeting_date": "2025-01-27",
            "year": 2025,
        }
        utterances = [
            {"start_sec": 0, "speaker": "Chair", "text": "Welcome to the meeting."},
            {"start_sec": 45, "speaker": "Chief", "text": "Here is the budget update."},
            {"start_sec": 100, "speaker": "Chair", "text": "Thank you Chief."},
            {"start_sec": 160, "speaker": "Speaker", "text": "Next item on the agenda."},
        ]
        chunks = chunk_utterances(video, utterances)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(chunks[0]["video_id"], "abc123")
        self.assertEqual(chunks[0]["year"], 2025)
        self.assertIn("Chair", chunks[0]["speakers"])


class TestGroundingGate(unittest.TestCase):
    def setUp(self):
        self.ref_map = {
            "S1": {
                "ref": "S1",
                "meeting_id": "vid1",
                "meeting": "OPSB Meeting - Jan 27, 2025",
                "date": "2025-01-27",
                "start_seconds": 120,
                "timestamp": "2:00",
                "speakers": "Chair",
                "excerpt": "The budget was approved.",
            },
            "S3": {
                "ref": "S3",
                "meeting_id": "vid2",
                "meeting": "OPSB Meeting - Feb 24, 2025",
                "date": "2025-02-24",
                "start_seconds": 600,
                "timestamp": "10:00",
                "speakers": "Chief",
                "excerpt": "Community safety report.",
            },
        }

    def test_valid_citations_renumbered_and_urls_stripped(self):
        raw = "The Board approved the budget [S3] and reviewed safety [S1, S3]. See https://example.com"
        answer, sources, grounded = ground_answer(raw, self.ref_map)
        self.assertTrue(grounded)
        self.assertNotIn("https://example.com", answer)
        self.assertIn("[1]", answer)
        self.assertIn("[2]", answer)
        self.assertEqual(len(sources), 2)
        self.assertEqual(sources[0]["url"], "https://www.youtube.com/watch?v=vid2&t=600s")
        self.assertEqual(sources[1]["url"], "https://www.youtube.com/watch?v=vid1&t=120s")

    def test_ungrounded_answer_replaced_with_refusal(self):
        raw = "Toronto Police Services Board met last week and approved a new policy."
        answer, sources, grounded = ground_answer(raw, self.ref_map)
        self.assertFalse(grounded)
        self.assertEqual(sources, [])
        self.assertEqual(answer, REFUSAL)

    def test_invented_citation_ref_rejected(self):
        raw = "The weather in Ottawa is sunny [S99]."
        answer, sources, grounded = ground_answer(raw, self.ref_map)
        self.assertFalse(grounded)
        self.assertEqual(sources, [])
        self.assertEqual(answer, REFUSAL)


if __name__ == "__main__":
    unittest.main()
