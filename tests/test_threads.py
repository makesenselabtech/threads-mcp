"""
Offline tests for the Threads search stack (no network, no credits).

Run from the project root:
    .venv/bin/python -m unittest discover -s threads/tests -t . -v
"""

from __future__ import annotations

import csv
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import requests  # noqa: E402

import threads_mcp.costs as threads_costs  # noqa: E402
import threads_mcp.posts as threads_posts  # noqa: E402
import threads_mcp.scenarios as sc  # noqa: E402
import threads_mcp.search as ts  # noqa: E402
from threads_mcp.client import SocialCrawlError  # noqa: E402
from threads_mcp.plan import make_plan  # noqa: E402


def post(url, author="a", likes=5, comments=1, tags=None, text="", topic=None):
    return {"post": {
        "url": url, "author": {"username": author}, "content": {"text": text},
        "engagement": {"likes": likes, "comments": comments},
        "ext": {"hashtags": tags, "topic_tag": topic}, "published_at": "2026-01-01T00:00:00Z",
    }}


class FakeApi:
    """Scripted stand-in for threads_client.search_posts: pages keyed by cursor."""

    def __init__(self, pages, price=1):
        self.pages = pages          # {cursor: items | Exception}
        self.price = price
        self.calls = []

    def __call__(self, api_key, term, **kw):
        self.calls.append((term, kw.get("cursor", ""), kw.get("coverage", ""), kw.get("limit")))
        page = self.pages.get(kw.get("cursor", ""), [])
        if isinstance(page, Exception):
            raise page
        nxt = page_next(self.pages, kw.get("cursor", ""))
        return {"data": {"items": page}, "credits_used": self.price, "credits_remaining": 1000,
                "pagination": {"next_cursor": nxt or None, "has_more": bool(nxt), "next_page_credits": self.price}}


def page_next(pages, cursor):
    keys = list(pages)
    i = keys.index(cursor)
    return keys[i + 1] if i + 1 < len(keys) else ""


def run(api, **kw):
    with mock.patch.object(ts, "search_posts", api):
        return ts.deep_search("key", **kw)


class PlanTests(unittest.TestCase):
    def test_requires_a_target(self):
        with self.assertRaises(ValueError):
            make_plan()

    def test_validation(self):
        for bad in ({"hashtags": "a", "limit": 0}, {"hashtags": "a", "limit": 101},
                    {"hashtags": "a", "topic_match": "fuzzy"}, {"hashtags": "a", "max_pages": -1},
                    {"hashtags": "a", "start_date": "05/01/2026"},
                    {"hashtags": "a", "start_date": "2026-02-01", "end_date": "2026-01-01"}):
            with self.assertRaises(ValueError, msg=bad):
                make_plan(**bad)

    def test_terms_and_auto_pages(self):
        p = make_plan(hashtags="#Moto, gymkhana moto")
        self.assertEqual(p.terms, ("#Moto", "#gymkhana"))
        self.assertEqual(p.max_pages, 1)
        self.assertEqual(make_plan(hashtags="a", target_matches=10).max_pages, 20)
        self.assertEqual(make_plan(hashtags="a", max_pages=999).max_pages, 50)
        self.assertEqual(make_plan(topic_tag="Small Business, Marketing").terms, ("Small Business", "Marketing"))


class MatchingTests(unittest.TestCase):
    def test_hashtag_matches_whole_tag_only(self):
        api = FakeApi({"": [post("1", tags=["motogymkhana"]), post("2", text="x #motogymkhanaX"),
                            post("3", text="so #MotoGymkhana!"), post("4", tags=["moto"])]})
        r = run(api, hashtags="motogymkhana")
        self.assertEqual([p["url"] for p in r["posts"]], ["1", "3"])

    def test_topic_exact_vs_contains(self):
        items = [post("1", topic="Business"), post("2", topic="Small Business"), post("3", topic=None)]
        exact = run(FakeApi({"": items}), topic_tag="business")
        contains = run(FakeApi({"": items}), topic_tag="business", topic_match="contains")
        self.assertEqual([p["url"] for p in exact["posts"]], ["1"])
        self.assertEqual([p["url"] for p in contains["posts"]], ["1", "2"])

    def test_keyword_applies_no_tag_filter(self):
        r = run(FakeApi({"": [post("1"), post("2")]}), query="coffee")
        self.assertEqual(r["summary"]["posts_matched"], 2)

    def test_engagement_filters(self):
        api = FakeApi({"": [post("1", likes=1, comments=0), post("2", likes=50, comments=10), post("3", likes=9, comments=0)]})
        self.assertEqual([p["url"] for p in run(api, query="x", min_engagement=10)["posts"]], ["2"])
        self.assertEqual([p["url"] for p in run(api, query="x", min_likes=9)["posts"]], ["2", "3"])
        self.assertEqual([p["url"] for p in run(api, query="x", min_comments=1)["posts"]], ["2"])

    def test_null_counters_do_not_crash(self):
        item = post("1")
        item["post"]["engagement"] = {"likes": None, "comments": None}
        r = run(FakeApi({"": [item]}), query="x")
        self.assertEqual(r["posts"][0]["engagement"], 0)


class PagingTests(unittest.TestCase):
    def pages(self):
        return {"": [post("1"), post("2")], "c1": [post("2"), post("3")], "c2": [post("4")]}

    def test_dedupes_across_pages(self):
        r = run(FakeApi(self.pages()), query="x", max_pages=5)
        self.assertEqual([p["url"] for p in r["posts"]], ["1", "2", "3", "4"])
        self.assertEqual(r["summary"]["stopped_because"], "no_more_results")
        self.assertEqual(r["summary"]["pages_fetched"], 3)

    def test_max_pages_and_cursor_resume(self):
        api = FakeApi(self.pages())
        r = run(api, query="x", max_pages=2)
        self.assertEqual(r["summary"]["stopped_because"], "max_pages")
        self.assertEqual(r["next_cursor"], "c2")
        r2 = run(FakeApi(self.pages()), query="x", max_pages=2, cursor=r["next_cursor"])
        self.assertEqual([p["url"] for p in r2["posts"]], ["4"])

    def test_target_matches_trims_exactly(self):
        r = run(FakeApi(self.pages()), query="x", target_matches=3)
        self.assertEqual(r["summary"]["posts_matched"], 3)
        self.assertEqual(r["summary"]["stopped_because"], "target_matches")
        r = run(FakeApi(self.pages()), query="x", target_matches=1)
        self.assertEqual(len(r["posts"]), 1)
        self.assertEqual(r["summary"]["extra_posts_dropped"], 1)

    def test_max_credits_stops_before_overspending(self):
        r = run(FakeApi(self.pages(), price=2), query="x", max_pages=5, max_credits=4)
        self.assertEqual(r["summary"]["stopped_because"], "max_credits")
        self.assertLessEqual(r["summary"]["credits_used"], 4)

    def test_error_after_first_page_returns_partial(self):
        pages = {"": [post("1")], "c1": SocialCrawlError({"type": "boom", "message": "x"})}
        r = run(FakeApi(pages), query="x", max_pages=5)
        self.assertEqual(r["summary"]["stopped_because"], "error")
        self.assertEqual(r["summary"]["error"]["type"], "boom")
        self.assertEqual(len(r["posts"]), 1)

    def test_timeout_after_first_page_is_partial_not_a_crash(self):
        pages = {"": [post("1")], "c1": TimeoutError("job did not finish")}
        r = run(FakeApi(pages), query="x", max_pages=5)
        self.assertEqual(r["summary"]["stopped_because"], "error")

    def test_first_page_error_raises(self):
        with self.assertRaises(requests.ConnectionError):
            run(FakeApi({"": requests.ConnectionError("down")}), query="x")

    def test_missing_api_key(self):
        with self.assertRaises(ValueError):
            ts.deep_search("", query="x")

    def test_multiple_terms_merge_and_dedupe(self):
        api = FakeApi({"": [post("1", tags=["a", "b"])]})
        r = run(api, hashtags="a, b")
        self.assertEqual(r["summary"]["posts_matched"], 1)
        self.assertEqual([c[0] for c in api.calls], ["#a", "#b"])
        self.assertIsNone(r["next_cursor"])
        self.assertIn("#a", r["next_cursors"])

    def test_max_seconds_stops(self):
        with mock.patch.object(ts.time, "monotonic", side_effect=[0, 1000, 1000, 1000]):
            r = run(FakeApi(self.pages()), query="x", max_pages=5, max_seconds=5)
        self.assertEqual(r["summary"]["stopped_because"], "max_seconds")


class FallbackTests(unittest.TestCase):
    def test_empty_default_retries_as_full(self):
        class Api(FakeApi):
            def __call__(self, api_key, term, **kw):
                self.calls.append((term, kw.get("cursor", ""), kw.get("coverage", ""), kw.get("limit")))
                items = [] if kw.get("coverage") != "full" else [post("1", tags=["niche"])]
                return {"data": {"items": items}, "credits_used": 3, "pagination": {"next_cursor": None, "has_more": False}}
        api = Api({})
        r = run(api, hashtags="niche", fallback_full=True)
        self.assertEqual([c[2] for c in api.calls], ["", "full"])
        self.assertEqual(r["summary"]["posts_matched"], 1)
        self.assertTrue(any("retried" in n for n in r["summary"]["notes"]))

    def test_no_fallback_gives_a_hint(self):
        r = run(FakeApi({"": []}), hashtags="niche")
        self.assertEqual(r["summary"]["posts_matched"], 0)
        self.assertTrue(any("fallback_full" in n for n in r["summary"]["notes"]))

    def test_full_mode_page_limit_is_capped(self):
        api = FakeApi({"": []})
        run(api, query="x", coverage="full", limit=100)
        self.assertEqual(api.calls[0][3], 50)

    def test_full_first_page_respects_budget(self):
        api = FakeApi({"": [post("1")]})
        r = run(api, query="x", coverage="full", limit=20, max_credits=10)
        self.assertEqual(api.calls, [])
        self.assertEqual(r["summary"]["stopped_because"], "max_credits")


class AuthorAndExportTests(unittest.TestCase):
    def test_authors_sorted_by_engagement_without_post_counts(self):
        posts = [threads_posts.compact_post(threads_posts.unwrap(p)) for p in
                 (post("1", "u1", 5, 2), post("2", "u1", 9, 1), post("3", "u2", 50, 10), post("4", "u3", 1, 0))]
        rows = threads_posts.aggregate_authors(posts)
        self.assertEqual([r["username"] for r in rows], ["u2", "u1", "u3"])
        self.assertNotIn("posts", rows[0])
        self.assertEqual(rows[1]["best_post"], "2")

    def test_csv_path_rules(self):
        d = Path(tempfile.mkdtemp())
        try:
            for bad in ("../evil", "a/b", ".hidden", "with space", "", "a\\b"):
                with self.assertRaises(ValueError, msg=bad):
                    threads_posts.export_paths(bad, d)
            p1, a1 = threads_posts.export_paths("moto", d)
            p1.write_text("x")
            p2, _ = threads_posts.export_paths("moto.csv", d)
            self.assertEqual((p1.name, a1.name, p2.name), ("moto.csv", "moto_authors.csv", "moto_2.csv"))
        finally:
            shutil.rmtree(d)

    def test_csv_neutralizes_formulas(self):
        d = Path(tempfile.mkdtemp())
        try:
            f = d / "x.csv"
            threads_posts.write_csv(f, [{"text": "=HYPERLINK(\"http://x\")", "author": "@evil", "hashtags": ["a", "b"], "likes": 3}],
                                    ["text", "author", "hashtags", "likes"])
            with f.open(encoding="utf-8-sig") as fh:
                row = list(csv.reader(fh))[1]
            self.assertEqual(row, ["'=HYPERLINK(\"http://x\")", "'@evil", "a b", "3"])
        finally:
            shutil.rmtree(d)

    def test_save_csv_keeps_full_set_and_returns_preview(self):
        d = Path(tempfile.mkdtemp())
        try:
            api = FakeApi({"": [post(str(i), f"u{i}") for i in range(15)]})
            with mock.patch.object(threads_posts, "EXPORT_DIR", d), \
                    mock.patch.object(ts, "export_paths", lambda n: threads_posts.export_paths(n, d)):
                r = run(api, query="x", save_csv="out")
            self.assertEqual(r["csv"]["posts_saved"], 15)
            self.assertEqual(len(r["posts"]), 10)
            with open(r["csv"]["posts_csv"], encoding="utf-8-sig") as fh:
                self.assertEqual(len(list(csv.reader(fh))), 16)
        finally:
            shutil.rmtree(d)

    def test_enrichment_merges_profiles(self):
        def users(api_key, name, **kw):
            return {"credits_used": 3, "data": {"items": [{"author": {"username": name, "followers": 42, "bio": "hi"}}]}}
        with mock.patch.object(ts, "search_users", users):
            r = run(FakeApi({"": [post("1", "u1")]}), query="x", enrich_top_authors=1)
        self.assertEqual(r["top_authors"][0]["followers"], 42)
        self.assertEqual(r["summary"]["credits_used"], 4)


class DiscoverTests(unittest.TestCase):
    def test_counts_real_tags(self):
        api = FakeApi({"": [post("1", topic="Small Business", tags=["Startup", "tips"]),
                            post("2", topic="Small Business", tags=["startup"]), post("3", topic="Business")]})
        with mock.patch.object(ts, "search_posts", api):
            r = ts.discover_tags("key", "business", pages=1)
        self.assertEqual(r["topic_tags"][0], {"tag": "Small Business", "posts": 2})
        self.assertEqual(r["hashtags"][0], {"tag": "startup", "posts": 2})

    def test_partial_on_error(self):
        api = FakeApi({"": [post("1", topic="A")], "c1": SocialCrawlError({"type": "x"})})
        with mock.patch.object(ts, "search_posts", api):
            r = ts.discover_tags("key", "q", pages=3)
        self.assertEqual(r["posts_scanned"], 1)
        self.assertEqual(r["error"], {"type": "x"})


class CostTests(unittest.TestCase):
    def test_estimate_makes_no_api_calls(self):
        with mock.patch.object(ts, "search_posts", side_effect=AssertionError("network!")):
            e = threads_costs.estimate_cost(hashtags="a, b", max_pages=10)
        self.assertEqual(e["total"]["max"], 3 * 20)

    def test_full_mode_costs_more_and_caps_at_budget(self):
        cheap = threads_costs.estimate_cost(hashtags="a", max_pages=10)["total"]
        full = threads_costs.estimate_cost(hashtags="a", max_pages=10, coverage="full")["total"]
        self.assertGreater(full["typical"], cheap["typical"])
        self.assertLessEqual(full["max"], 500)
        self.assertGreater(threads_costs.estimate_cost(hashtags="a", max_pages=10, coverage="full", max_credits=0)["total"]["max"], 500)

    def test_enrichment_is_added_outside_the_cap(self):
        e = threads_costs.estimate_cost(hashtags="a", max_pages=50, coverage="full", enrich_top_authors=10)
        self.assertEqual(e["total"]["max"], 500 + 30)

    def test_fallback_scenario_reported(self):
        e = threads_costs.estimate_cost(hashtags="niche", fallback_full=True, max_pages=2)
        self.assertIn("if_hashtags_are_niche_typical", e)

    def test_invalid_args_rejected_like_the_real_run(self):
        with self.assertRaises(ValueError):
            threads_costs.estimate_cost(hashtags="a", limit=0)


class ScenarioTests(unittest.TestCase):
    def comments(self, *likes):
        return {"credits_used": 1, "data": {"items": [
            {"comment": {"author": {"username": f"c{i}"}, "text": "t", "engagement": {"likes": n}}}
            for i, n in enumerate(likes)]}}

    def test_window_rules(self):
        self.assertEqual(sc.resolve_window(0, "", "")[2], None)
        start, end, echo = sc.resolve_window(3, "", "2026-05-10")
        self.assertEqual((start, end), ("2026-05-08", "2026-05-10"))
        self.assertEqual(echo["timezone"], "UTC")
        with self.assertRaises(ValueError):
            sc.resolve_window(2, "2026-01-01", "")  # days + start_date is ambiguous
        with self.assertRaises(ValueError):
            sc._resolve_date_window(1, "yesterday")

    def test_browse_delegates_with_topics_and_dates(self):
        api = FakeApi({"": [post("1", topic="Business"), post("2", topic="Small Business"), post("3", topic="Cats")]})
        with mock.patch.object(ts, "search_posts", api):
            r = sc.browse_posts("key", topic_tag="business", topic_match="contains", days=2, end_date="2026-05-10")
        self.assertEqual([p["url"] for p in r["posts"]], ["1", "2"])
        self.assertEqual(r["date_window"]["start_date"], "2026-05-09")
        self.assertEqual(api.calls[0][0], "business")

    def test_browse_dry_run_makes_no_calls(self):
        with mock.patch.object(ts, "search_posts", side_effect=AssertionError("network!")):
            r = sc.browse_posts("key", topic_tag="a, b", max_pages=3, dry_run=True)
        self.assertTrue(r["dry_run"])
        self.assertIsNone(r["date_window"])

    def test_top_posts_ranks_and_attaches_replies(self):
        api = FakeApi({"": [post("1", likes=5, comments=0), post("2", likes=100, comments=5), post("3", likes=50, comments=0)]})
        with mock.patch.object(ts, "search_posts", api), \
                mock.patch.object(sc, "get_post_comments", lambda k, url, **kw: self.comments(1, 9, 4)):
            r = sc.get_top_posts_with_comments("key", query="x", posts_limit=2, comments_per_post=2)
        self.assertEqual([p["url"] for p in r["top_posts"]], ["2", "3"])
        self.assertEqual([c["engagement"]["likes"] for c in r["top_posts"][0]["top_comments"]], [9, 4])
        self.assertEqual(r["credits_used_total"], 1 + 2)

    def test_top_posts_reply_failure_is_isolated(self):
        api = FakeApi({"": [post("1", likes=9), post("2", likes=8)]})

        def comments(key, url, **kw):
            if url == "1":
                raise TimeoutError("slow job")
            return self.comments(3)
        with mock.patch.object(ts, "search_posts", api), mock.patch.object(sc, "get_post_comments", comments):
            r = sc.get_top_posts_with_comments("key", query="x", posts_limit=2)
        self.assertIn("slow job", r["top_posts"][0]["comments_error"])
        self.assertEqual(len(r["top_posts"][1]["top_comments"]), 1)

    def test_top_posts_validation_and_dry_run(self):
        for bad in ({"rank_by": "views"}, {"posts_limit": 0}, {"comments_per_post": 51}, {"search_pages": 0}):
            with self.assertRaises(ValueError, msg=bad):
                sc.get_top_posts_with_comments("key", query="x", **bad)
        with mock.patch.object(ts, "search_posts", side_effect=AssertionError("network!")), \
                mock.patch.object(sc, "get_post_comments", side_effect=AssertionError("network!")):
            r = sc.get_top_posts_with_comments("key", query="x", posts_limit=4, dry_run=True)
        self.assertEqual(r["breakdown"][-1]["typical"], 4)
        self.assertEqual(r["date_window"]["timezone"], "UTC")


if __name__ == "__main__":
    unittest.main()
