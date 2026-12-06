"""
Offline tests for the spending guard: no paid call may run before the user has
seen the balance and the estimate (confirmed=true). No network, no credits.

    .venv/bin/python -m unittest discover -s threads/tests -t . -v
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

import threads_mcp.client as client
import threads_mcp.gate as gate
import threads_mcp.mcp_common as common
import threads_mcp.server_accounts as acc
import threads_mcp.server_comments as com
import threads_mcp.server_research as srv
import threads_mcp.style as style_mod
import threads_mcp.writing as wr_mod
import threads_mcp.server_writing as wri
import threads_mcp.scenarios as scn
from threads_mcp.transport import SocialCrawlError

BALANCE = {"balance": 14324, "credits_per_day": 145, "days_left": 98}


_SERVERS = (srv, acc, com, wri)


def find(name):
    """The tool function `name`, wherever it lives (each server module holds its own tools)."""
    for m_ in _SERVERS:
        if hasattr(m_, name):
            return getattr(m_, name)
    raise AttributeError(name)


def tool_calls():
    """(tool name, its arguments, module and function that perform the PAID call)."""
    return [
        ("threads_search_hashtag", {"hashtags": "moto"}, srv, "deep_search"),
        ("threads_search_topic", {"topic_tag": "Business"}, srv, "deep_search"),
        ("threads_search_keyword", {"query": "coffee"}, srv, "deep_search"),
        ("threads_discover_tags", {"query": "business"}, srv, "discover_tags"),
        ("threads_enrich_authors", {"usernames": "a, b"}, acc, "enrich_authors"),
        ("threads_browse_posts", {"query": "coffee", "days": 1}, scn, "deep_search"),
        ("threads_top_posts", {"query": "coffee"}, scn, "deep_search"),
        ("threads_post_comments", {"url": "https://www.threads.com/@a/post/X"}, srv, "get_post_comments"),
        ("threads_search_users", {"query": "moto"}, acc, "search_users"),
        ("threads_post_brief", {"style_handle": "me", "query": "x", "days": 2}, wr_mod, "deep_search"),
        ("threads_style_profile", {"style_handle": "me"}, style_mod, "get_user_posts"),
        ("threads_comment_context", {"post_url": "https://www.threads.com/@a/post/X", "style_handle": "me"}, style_mod, "get_user_posts"),
    ]


class GuardTests(unittest.TestCase):
    def setUp(self):
        feeds = tempfile.TemporaryDirectory(); self.addCleanup(feeds.cleanup)       # tests must never write the real cache
        fc = mock.patch.object(style_mod, "FEED_CACHE_FILE", Path(feeds.name) / "f.json"); fc.start(); self.addCleanup(fc.stop)
        for m_ in (common, srv, acc, com, wri):  # tests must not need a real .env
            key = mock.patch.object(m_, "API_KEY", "test-key"); key.start(); self.addCleanup(key.stop)
        for fn in ("search_posts", "search_users", "get_post_comments", "get_balance", "get_post", "get_user_posts"):
            for mod in ("threads_mcp.client", "threads_mcp.search", "threads_mcp.scenarios", "threads_mcp.style", "threads_mcp.server_research",
                        "threads_mcp.server_accounts", "threads_mcp.server_comments", "threads_mcp.server_writing", "threads_mcp.writing", "threads_mcp.mcp_common", "threads_mcp.gate"):
                m = __import__(mod, fromlist=["x"])
                if hasattr(m, fn) and fn != "get_balance":
                    p = mock.patch.object(m, fn, side_effect=AssertionError(f"NETWORK: {mod}.{fn} was called"))
                    p.start(); self.addCleanup(p.stop)
        patcher = mock.patch.object(gate, "get_balance", return_value=BALANCE)
        self.balance = patcher.start()
        self.addCleanup(patcher.stop)
        conf = mock.patch.object(gate.settings, "CONFIRM_BEFORE_SPENDING", True)
        conf.start()
        self.addCleanup(conf.stop)

    def test_every_paid_tool_holds_until_confirmed(self):
        for name, kwargs, module, target in tool_calls():
            with self.subTest(tool=name), mock.patch.object(module, target, side_effect=AssertionError("PAID CALL RAN")):
                reply = find(name)(**kwargs)
                self.assertEqual(reply["status"], "needs_confirmation", reply)
                self.assertEqual(reply["credits_balance"], 14324)
                self.assertIn("min", reply["estimate"])
                self.assertIn("confirmed=true", reply["instruction"])
                self.assertIn("14324", reply["ask_the_user"])

    def test_confirmed_runs_the_paid_call(self):
        search_result = {"summary": {"credits_used": 0, "topic_tag": None, "topic_match": None, "posts_found": 0,
                                     "posts_matched": 0, "pages_fetched": 0, "stopped_because": "x", "notes": None,
                                     "error": None}, "posts": []}
        for name, kwargs, module, target in tool_calls():
            with self.subTest(tool=name):
                style_mod.FEED_CACHE_FILE.unlink(missing_ok=True)      # every tool starts with a cold style cache
                fake = mock.Mock(return_value=search_result)
                if target == "enrich_authors":
                    fake.return_value = ({}, 0, [])
                if name == "threads_post_brief":
                    fake = mock.Mock(return_value={**search_result, "posts": []})
                    st = mock.patch.object(style_mod, "get_user_posts", mock.Mock(return_value={"data": {"items": []}}))
                    st.start(); self.addCleanup(st.stop)
                if name == "threads_comment_context":  # the whole bundle is stubbed: only "did it run after yes" matters
                    fake = mock.Mock(side_effect=lambda *a, **k: {"success": True, "data": {"items": []}})
                    for stub in ("get_post_comments", "get_post"):
                        ctx = mock.patch.object(style_mod, stub, fake)
                        ctx.start(); self.addCleanup(ctx.stop)
                with mock.patch.object(module, target, fake):
                    find(name)(confirmed=True, **kwargs)
                self.assertTrue(fake.called, f"{name} did not run after confirmation")

    def test_unconfirmed_call_spends_nothing_and_only_reads_the_free_balance(self):
        with mock.patch.object(srv, "deep_search", side_effect=AssertionError("PAID")):
            srv.threads_search_hashtag(hashtags="moto", mode="bulk")
        self.balance.assert_called_once()

    def test_dry_run_shows_balance_without_asking(self):
        with mock.patch.object(srv, "deep_search", side_effect=AssertionError("PAID")):
            reply = srv.threads_search_topic(topic_tag="Business", target_matches=10, dry_run=True)
        self.assertTrue(reply["dry_run"])
        self.assertEqual(reply["credits_balance"], 14324)
        self.assertNotIn("status", reply)

    def test_browse_and_top_dry_run_show_balance_too(self):
        for name, kwargs in (("threads_browse_posts", {"query": "x", "days": 1}), ("threads_top_posts", {"query": "x"})):
            with self.subTest(tool=name), mock.patch.object(scn, "deep_search", side_effect=AssertionError("PAID")):
                reply = find(name)(dry_run=True, **kwargs)
                self.assertEqual(reply["credits_balance"], 14324)
                self.assertIn("date_window", reply)

    def test_bad_arguments_fail_before_any_balance_call(self):
        reply = srv.threads_search_hashtag(hashtags="a", start_date="yesterday")
        self.assertFalse(reply["success"])
        self.balance.assert_not_called()

    def test_balance_lookup_failure_still_holds(self):
        self.balance.side_effect = SocialCrawlError({"type": "auth", "message": "bad key"})
        with mock.patch.object(srv, "deep_search", side_effect=AssertionError("PAID")):
            reply = srv.threads_search_keyword(query="x")
        self.assertEqual(reply["status"], "needs_confirmation")
        self.assertIsNone(reply["credits_balance"])
        self.assertIn("could not read", reply["balance_error"])
        self.assertIn("balance unknown", reply["ask_the_user"])

    def test_network_error_on_balance_is_handled(self):
        self.balance.side_effect = requests.ConnectionError("down")
        reply = srv.threads_search_keyword(query="x")
        self.assertEqual(reply["status"], "needs_confirmation")

    def test_low_balance_is_flagged(self):
        self.balance.return_value = {"balance": 3, "credits_per_day": None, "days_left": None}
        reply = srv.threads_search_hashtag(hashtags="moto", mode="deep")
        self.assertIn("WARNING", reply["ask_the_user"])
        self.balance.return_value = {"balance": 25, "credits_per_day": None, "days_left": None}
        reply = srv.threads_search_hashtag(hashtags="moto", mode="deep")
        self.assertIn("may not cover the maximum", reply["ask_the_user"])

    def test_niche_hashtag_cost_is_part_of_the_question(self):
        reply = srv.threads_search_hashtag(hashtags="niche", fallback_full=True, mode="quick")
        self.assertIn("niche", reply["ask_the_user"])
        self.assertGreater(reply["estimate"]["if_hashtags_are_niche_typical"], 3)

    def test_guard_can_be_switched_off(self):
        with mock.patch.object(gate.settings, "CONFIRM_BEFORE_SPENDING", False), \
                mock.patch.object(srv, "deep_search", return_value={"ok": True}) as run:
            reply = srv.threads_search_keyword(query="x")
        self.assertTrue(reply["ok"]); self.assertIn("next_steps", reply)
        self.balance.assert_not_called()
        run.assert_called_once()

    def test_failure_of_the_paid_call_is_an_error_payload(self):
        with mock.patch.object(srv, "deep_search", side_effect=TimeoutError("slow")):
            reply = srv.threads_search_keyword(query="x", confirmed=True)
        self.assertFalse(reply["success"])

    def test_balance_tool_is_free_and_not_gated(self):
        with mock.patch.object(common, "get_balance", return_value=BALANCE):
            self.assertEqual(common.threads_balance(), BALANCE)


class BalanceClientTests(unittest.TestCase):
    def test_only_safe_fields_are_kept(self):
        body = {"success": True, "data": {
            "balance": 14324, "runway": {"credits_per_day": 145, "days_left": 98},
            "checkout_url": "https://example.test/checkout?token=SECRET", "top_up_url": "https://example.test/pay"}}
        with mock.patch.object(client, "get_json", return_value=body):
            result = client.get_balance("key")
        self.assertEqual(result, {"balance": 14324, "credits_per_day": 145, "days_left": 98})
        self.assertNotIn("SECRET", str(result))

    def test_api_error_raises(self):
        with mock.patch.object(client, "get_json", return_value={"success": False, "error": {"type": "auth"}}):
            with self.assertRaises(SocialCrawlError):
                client.get_balance("key")


class EstimatorTests(unittest.TestCase):
    def test_simple_estimators_have_the_same_shape(self):
        from threads_mcp import costs
        for est in (costs.estimate_discover(pages=2), costs.estimate_discover(pages=2, coverage="full"),
                    costs.estimate_enrich(10), costs.estimate_comments(), costs.estimate_users(limit=5, profile=True)):
            self.assertLessEqual(est["total"]["min"], est["total"]["typical"])
            self.assertLessEqual(est["total"]["typical"], est["total"]["max"])
            self.assertTrue(est["breakdown"])
        self.assertEqual(costs.estimate_discover(pages=2)["total"]["typical"], 6)  # measured: 2 pages of 50 posts
        self.assertEqual(costs.estimate_enrich(100)["total"]["max"], 75)            # capped at 25 authors


if __name__ == "__main__":
    unittest.main()
