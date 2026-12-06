import unittest

from threads_mcp.next_steps import next_steps


class NextStepsTests(unittest.TestCase):
    def test_empty_search_points_to_discovery(self):
        steps = next_steps("threads_search_topic", {"summary": {"posts_matched": 0}})
        self.assertTrue(any("threads_discover_tags" in s for s in steps))

    def test_early_stop_offers_continue(self):
        steps = next_steps("threads_search_hashtag", {"summary": {"posts_matched": 3, "stopped_because": "max_pages"}, "next_cursor": "c"})
        self.assertTrue(any("next_cursor" in s for s in steps))

    def test_error_payload(self):
        self.assertIn("failed", next_steps("threads_top_posts", {"success": False})[0])

    def test_comment_context_offers_tones_and_no_posting(self):
        steps = " ".join(next_steps("threads_comment_context", {}))
        self.assertIn("tones", steps); self.assertIn("nothing is posted", steps)

    def test_every_tool_is_covered_or_empty(self):
        for t in ("threads_unknown",):
            self.assertEqual(next_steps(t, {}), [])


if __name__ == "__main__":
    unittest.main()
