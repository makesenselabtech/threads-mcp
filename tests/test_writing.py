import tempfile
import unittest
from pathlib import Path
from unittest import mock

from threads_mcp import style, writing
from threads_mcp.client import SocialCrawlError
from threads_mcp.posts import compact_post, unwrap
from tests.test_real_shapes import load

WIN = {"days": 2}


def search_result(n=5, credits=3):
    """A deep_search answer built from the RECORDED search fixture, repeated and given different engagement."""
    item = load("search_topic")["data"]["items"][0]
    posts = []
    for i in range(n):
        p = compact_post(unwrap(item))
        p.update(url=f"https://www.threads.com/@person{i}/post/P{i}", text=f"Текст поста {i}? Вторая строка.\n- пункт", likes=i * 10, comments=i, engagement=i * 10 + i)
        posts.append(p)
    return {"summary": {"credits_used": credits, "pages_fetched": 1, "posts_found": n, "stopped_because": "max_pages", "credits_remaining": 999,
                        "error": None, "notes": None}, "posts": posts}


class _Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        for name, val in (("FEED_CACHE_FILE", Path(tmp.name) / "f.json"), ("EXPORT_DIR", Path(tmp.name))):
            p = mock.patch.object(style, name, val); p.start(); self.addCleanup(p.stop)
        self.search = mock.patch.object(writing, "deep_search", return_value=search_result()).start()
        self.feed = mock.patch.object(style, "get_user_posts", return_value=load("user_posts")).start()
        self.addCleanup(mock.patch.stopall)


class BriefTests(_Base):
    def run_brief(self, **kw):
        args = dict(style_handle="@Me", query="бизнес Белград", **WIN); args.update(kw)
        return writing.post_brief("k", **args)

    def test_top_posts_are_ranked_by_likes_plus_comments_only(self):
        out = self.run_brief(posts_limit=3)
        self.assertEqual([p["engagement"] for p in out["source_posts"]], [44, 33, 22])
        self.assertEqual([p["rank"] for p in out["source_posts"]], [1, 2, 3])
        self.assertNotIn("typical", str(out["criteria"]).lower())        # no comparison with the author's usual numbers

    def test_window_comes_from_the_user_and_is_echoed(self):
        out = self.run_brief(days=5, end_date="2026-12-06")
        self.assertEqual(out["date_window"]["start_date"], "2026-12-02")
        kw = self.search.call_args.kwargs
        self.assertEqual((kw["start_date"], kw["end_date"]), ("2026-12-02", "2026-12-06"))

    def test_no_window_no_style_or_no_single_criterion_is_refused(self):
        with self.assertRaisesRegex(ValueError, "window"):
            writing.post_brief("k", style_handle="me", query="x")
        with self.assertRaisesRegex(ValueError, "style_handle"):
            writing.post_brief("k", style_handle=" ", query="x", **WIN)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            writing.post_brief("k", style_handle="me", query="x", hashtags="y", **WIN)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            writing.post_brief("k", style_handle="me", **WIN)
        self.search.assert_not_called()

    def test_words_use_real_keyword_search_tags_use_the_cheap_one(self):
        self.run_brief(); self.assertEqual(self.search.call_args.kwargs["coverage"], "full")
        self.run_brief(query="", topic_tag="Business"); self.assertEqual(self.search.call_args.kwargs["coverage"], "")
        self.run_brief(query="", hashtags="belgrade"); self.assertEqual(self.search.call_args.kwargs["hashtags"], "belgrade")

    def test_mode_sets_the_depth(self):
        self.run_brief(mode="deep")
        kw = self.search.call_args.kwargs
        self.assertEqual((kw["target_matches"], kw["max_credits"]), (30, 200))
        with self.assertRaises(ValueError):
            self.run_brief(mode="wild")

    def test_shortfall_is_reported_with_numbers(self):
        out = self.run_brief(posts_limit=10)
        self.assertEqual(len(out["source_posts"]), 5)
        self.assertIn("Only 5 of the requested 10", out["shortfall"])
        self.assertNotIn("shortfall", self.run_brief(posts_limit=5))

    def test_style_comes_from_the_style_account_and_is_cached(self):
        first = self.run_brief()
        self.assertEqual(first["style_account"], "me")
        self.assertEqual(len(first["style_posts"]), 7)
        self.assertEqual(first["credits_used"], 3 + 1)
        second = self.run_brief()
        self.assertTrue(second["style_from_cache"]); self.assertEqual(second["credits_used"], 3)
        self.feed.assert_called_once()

    def test_style_failure_is_not_fatal(self):
        self.feed.side_effect = SocialCrawlError({"message": "private account"})
        out = self.run_brief()
        self.assertEqual(len(out["source_posts"]), 5)
        self.assertIn("private account", out["style_error"])

    def test_estimate_adds_the_style_account_unless_cached(self):
        kw = dict(style_handle="me", query="x", **WIN)
        cold = writing.estimate_post_brief(**kw)["total"]["typical"]
        style.style_feed("k", "me")
        warm = writing.estimate_post_brief(**kw)["total"]["typical"]
        self.assertEqual(cold - warm, 1)
        self.assertIn("date_window", writing.estimate_post_brief(**kw))
        self.assertGreater(writing.estimate_post_brief(**{**kw, "mode": "deep"})["total"]["max"], writing.estimate_post_brief(**kw)["total"]["max"])

    def test_how_to_write_carries_the_rules(self):
        text = self.run_brief()["how_to_write"]
        for must in ("ANGLE", "Do NOT reproduce", "Do NOT invent", "language", "Nothing is posted"):
            self.assertIn(must, text)


class PatternTests(unittest.TestCase):
    def test_pattern_stats(self):
        st = writing.pattern_stats(["Первая строка?\nвторая", "- пункт\n- ещё", "Без вопроса 🙂"])
        self.assertEqual(st["posts_measured"], 3)
        self.assertEqual(st["share_with_question"], 0.33)
        self.assertEqual(st["share_with_emoji"], 0.33)
        self.assertEqual(st["share_list_formatted"], 0.33)
        self.assertEqual(st["hooks"][0], "Первая строка?")
        self.assertEqual(writing.pattern_stats([]), {})


class ProfileTests(_Base):
    def test_profile_loads_the_feed_once(self):
        out = writing.style_profile("k", "@exampleuser")
        self.assertEqual((out["posts_loaded"], out["credits_used"], out["from_cache"]), (7, 1, False))
        self.assertIn("hooks", out["style_patterns"])
        again = writing.style_profile("k", "exampleuser")
        self.assertEqual((again["credits_used"], again["from_cache"]), (0, True))
        self.assertEqual(writing.estimate_style_profile("exampleuser")["total"]["typical"], 0)

    def test_profile_needs_a_handle(self):
        with self.assertRaises(ValueError):
            writing.estimate_style_profile("")


if __name__ == "__main__":
    unittest.main()
