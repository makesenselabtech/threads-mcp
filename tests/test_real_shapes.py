"""Parsing tests on RECORDED real API responses (anonymised) instead of invented shapes.

threads/tests/fixtures/<name>.json are real SocialCrawl answers with handles, ids, links and texts replaced.
When the API changes shape, re-record the fixture and these tests show what broke.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

from threads_mcp import style
from threads_mcp.posts import compact_post, unwrap

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class UserPostsShape(unittest.TestCase):
    def setUp(self):
        self.body = load("user_posts")
        self.items = self.body["data"]["items"]

    def test_envelope(self):
        for key in ("success", "data", "credits_used", "credits_remaining", "pagination"):
            self.assertIn(key, self.body)
        self.assertEqual(self.body["credits_used"], 1)
        self.assertFalse(self.body["pagination"]["has_more"])           # user/posts has no cursor

    def test_items_wrap_the_post(self):
        for item in self.items:
            self.assertIn("post", item)
            self.assertIs(unwrap(item), item["post"])

    def test_post_view_reads_the_real_fields(self):
        for item in self.items:
            v = style._post_view(unwrap(item))
            self.assertTrue(v["url"].startswith("https://www.threads.com/@exampleuser/post/"))
            self.assertTrue(v["text"])
            self.assertEqual(v["author"], "exampleuser")
            self.assertIsInstance(v["likes"], int)
            self.assertIsNone(v["in_reply_to_url"])                     # the profile feed holds top-level posts only

    def test_compact_post_survives_null_fields(self):
        c = compact_post(unwrap(self.items[0]))
        self.assertEqual(c["author"], "exampleuser")
        self.assertIsInstance(c["likes"], int)

    def test_style_stats_on_recorded_posts(self):
        texts = [style._post_view(unwrap(i))["text"] for i in self.items]
        stats = style.style_stats(texts)
        self.assertEqual(stats["comments_measured"], len(texts))
        self.assertGreater(stats["avg_chars"], 0)


class PostAndRepliesShape(unittest.TestCase):
    def test_post_endpoint_returns_post_and_computed(self):
        body = load("post")
        self.assertEqual(set(body["data"]), {"post", "computed"})
        post = body["data"]["post"]
        self.assertIs(unwrap(body["data"]), post)
        for key in ("url", "content", "author", "engagement", "ext", "published_at"):
            self.assertIn(key, post)
        for key in ("in_reply_to_url", "in_reply_to_username", "topic_tag", "hashtags"):
            self.assertIn(key, post["ext"])

    def test_comments_endpoint_has_replies_only_and_no_post(self):
        data = load("post_comments")["data"]
        self.assertIn("items", data)
        self.assertNotIn("post", data)                               # the docs promise one, the real API does not send it
        first = data["items"][0]["comment"]
        for key in ("text", "author", "engagement", "published_at", "url"):
            self.assertIn(key, first)
        self.assertIn("likes", first["engagement"])
        self.assertIn("replies", first["engagement"])                 # replies, not "comments", on a reply

    def test_search_items_have_the_canonical_post_and_a_cursor(self):
        body = load("search_topic")
        self.assertTrue(body["pagination"]["has_more"])
        self.assertEqual(body["pagination"]["next_page_credits"], 1)
        for item in body["data"]["items"]:
            c = compact_post(unwrap(item))
            self.assertTrue(c["url"] and c["text"])
            self.assertIn("topic_tag", item["post"]["ext"])


if __name__ == "__main__":
    unittest.main()
