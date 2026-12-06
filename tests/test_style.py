import tempfile
import unittest
from pathlib import Path
from unittest import mock

from threads_mcp import style
from threads_mcp.client import SocialCrawlError
from tests.test_real_shapes import load

T = "https://www.threads.com/@exampleuser/post/T"
C1 = "https://www.threads.com/@me/post/C1"
P1 = "https://www.threads.com/@a/post/P1"


def reply_post(url, text, reply_to):
    body = load("post")
    post = body["data"]["post"]
    post.update(url=url)
    post["content"]["text"] = text
    post["ext"]["in_reply_to_url"] = reply_to
    return body


class _Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        for name, val in (("CACHE_FILE", Path(tmp.name) / "c.json"), ("FEED_CACHE_FILE", Path(tmp.name) / "f.json"), ("EXPORT_DIR", Path(tmp.name))):
            p = mock.patch.object(style, name, val); p.start(); self.addCleanup(p.stop)
        self.posts = {
            C1: reply_post(C1, "согласен, но есть нюанс?", P1),
            P1: reply_post(P1, "Текст родителя", None),
        }
        self.calls = []
        for name, fn in (("get_post", self._fake_post), ("get_post_comments", self._fake_comments), ("get_user_posts", self._fake_feed)):
            p = mock.patch.object(style, name, side_effect=fn); p.start(); self.addCleanup(p.stop)

    def _fake_post(self, key, url):
        self.calls.append(("post", url))
        if url == T:
            return load("post")                      # the recorded real answer
        if url not in self.posts:
            raise SocialCrawlError({"message": "not found"})
        return self.posts[url]

    def _fake_comments(self, key, url, **kw):
        self.calls.append(("comments", url))
        return load("post_comments")                 # the recorded real answer: replies only, no post

    def _fake_feed(self, key, handle):
        self.calls.append(("feed", handle))
        return load("user_posts")


class StyleTests(_Base):
    def test_parse_urls(self):
        self.assertEqual(style.parse_urls("https://www.threads.com/@a/post/1, https://www.threads.com/@a/post/1\nhttps://threads.net/@b/post/2."),
                         ["https://www.threads.com/@a/post/1", "https://threads.net/@b/post/2"])

    def test_target_post_comes_from_the_post_endpoint_not_from_comments(self):
        out = style.comment_context("k", T, style_handle="exampleuser")
        self.assertTrue(out["target_post"]["text"])
        self.assertEqual(out["target_post"]["author"], "exampleuser")
        self.assertIn(("post", T), self.calls)
        self.assertEqual(out["credits_used"], 3)                    # post 1 + replies 1 + style account's posts 1

    def test_replies_are_parsed_from_the_real_shape_and_sorted_by_likes(self):
        out = style.comment_context("k", T, style_handle="exampleuser", replies_to_show=5)
        replies = out["target_top_replies"]
        self.assertEqual(len(replies), 1)                           # the recorded answer holds one reply (total 2, one dropped by the API)
        self.assertTrue(replies[0]["author"].startswith("person"))
        self.assertTrue(replies[0]["text"])
        two = load("post_comments")
        two["data"]["items"].append({"comment": {"text": "popular", "author": {"username": "p"}, "engagement": {"likes": 99}}})
        with mock.patch.object(style, "get_post_comments", return_value=two):
            top = style.comment_context("k", T, style_handle="exampleuser", replies_to_show=5)["target_top_replies"]
        self.assertEqual(top[0]["text"], "popular")                 # sorted by likes

    def test_zero_replies_costs_one_credit_less(self):
        out = style.comment_context("k", T, style_handle="exampleuser", replies_to_show=0)
        self.assertEqual(out["credits_used"], 2)
        self.assertNotIn("comments", [c[0] for c in self.calls])
        self.assertEqual(out["target_top_replies"], [])

    def test_replies_failure_is_not_fatal(self):
        with mock.patch.object(style, "get_post_comments", side_effect=SocialCrawlError({"message": "boom"})):
            out = style.comment_context("k", T, style_handle="exampleuser")
        self.assertTrue(out["target_post"]["text"])
        self.assertIn("boom", out["replies_error"])

    def test_estimate_matches_what_runs(self):
        urls = f"{C1} https://www.threads.com/@me/post/C2"
        self.assertEqual(style.estimate_comment_context(urls, style_handle="x")["total"]["typical"], 1 + 1 + 1 + 4)
        self.assertEqual(style.estimate_comment_context("", style_handle="x", replies_to_show=0)["total"]["typical"], 2)
        out = style.comment_context("k", T, C1, style_handle="x")
        self.assertEqual(out["credits_used"], 1 + 1 + 1 + 2)

    def test_comment_samples_cache(self):
        out = style.comment_context("k", T, C1, replies_to_show=0)
        self.assertEqual(out["my_style_samples"][0]["parent_text"], "Текст родителя")
        self.assertEqual(out["credits_used"], 1 + 2)
        again = style.comment_context("k", T, C1, replies_to_show=0)
        self.assertEqual(again["credits_used"], 1)                  # the cached comment is free
        self.assertEqual(style.estimate_comment_context(C1, replies_to_show=0)["total"]["typical"], 1)

    def test_style_stats_on_comments(self):
        out = style.comment_context("k", T, C1, replies_to_show=0)
        self.assertEqual(out["style_stats"]["share_with_question"], 1.0)

    def test_style_handle_alone_uses_the_recorded_feed(self):
        out = style.comment_context("k", T, style_handle="@exampleuser", replies_to_show=0)
        self.assertEqual(len(out["my_recent_posts"]), 7)
        self.assertIn("avg_chars", out["posts_style_stats"])
        self.assertIn(("feed", "exampleuser"), self.calls)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            style.comment_context("k", "nope", C1)
        with self.assertRaises(ValueError):
            style.comment_context("k", T, "")

    def test_failed_sample_is_reported_not_fatal(self):
        out = style.comment_context("k", T, f"{C1} https://www.threads.com/@me/post/MISSING", replies_to_show=0)
        self.assertEqual(len(out["errors"]), 1)
        self.assertEqual(len(out["my_style_samples"]), 1)



class StyleFeedCacheTests(_Base):
    """style_feed: one credit, then free for 24 hours; handles are normalised."""

    def test_second_load_is_free_and_handle_is_normalised(self):
        first = style.comment_context("k", T, style_handle="@ExampleUser", replies_to_show=0)
        self.assertEqual(first["credits_used"], 2)
        second = style.comment_context("k", T, style_handle="exampleuser", replies_to_show=0)
        self.assertEqual(second["credits_used"], 1)                 # only the target post
        self.assertEqual([c for c in self.calls if c[0] == "feed"], [("feed", "exampleuser")])
        self.assertTrue(style.feed_is_cached("@EXAMPLEUSER"))

    def test_estimate_knows_about_the_cache(self):
        self.assertEqual(style.estimate_comment_context("", style_handle="x", replies_to_show=0)["total"]["typical"], 2)
        style.style_feed("k", "x")
        self.assertEqual(style.estimate_comment_context("", style_handle="x", replies_to_show=0)["total"]["typical"], 1)

    def test_stale_cache_is_reloaded(self):
        style.style_feed("k", "x")
        path = style.FEED_CACHE_FILE
        import json
        data = json.loads(path.read_text())
        data["x"]["fetched_at"] = "2020-01-01T00:00:00+00:00"
        path.write_text(json.dumps(data))
        self.assertFalse(style.feed_is_cached("x"))
        self.assertEqual(style.style_feed("k", "x")[1], 1)

    def test_empty_handle_is_refused(self):
        with self.assertRaises(ValueError):
            style.style_feed("k", "  @ ")


if __name__ == "__main__":
    unittest.main()
