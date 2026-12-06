"""Offline tests of the lead base: flattening, the Excel store, the tool wiring. No network, no credits."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import threads_mcp.leads as leads
import threads_mcp.leads_store as store
import threads_mcp.mcp_common as common
import threads_mcp.scenarios as sc
import threads_mcp.search as ts
import threads_mcp.server_leads as srv
from tests.test_real_shapes import load
from tests.test_threads import FakeApi, post

try:
    import openpyxl
except ImportError:          # the xlsx extra is optional
    openpyxl = None

needs_xlsx = unittest.skipIf(openpyxl is None, "openpyxl not installed")


def row(user, url, **kw):
    return {"campaign": "c", "username": user, "comment_url": url, "comment_text": "t", **kw}


def top_result():
    """The real recorded replies, run through the real top-posts code."""
    api = FakeApi({"": [post("https://www.threads.com/@a/post/P", author="a", likes=9)]})
    with mock.patch.object(ts, "search_posts", api), mock.patch.object(sc, "get_post_comments", lambda k, u, **kw: load("post_comments")):
        return sc.get_top_posts_with_comments("key", query="x", posts_limit=1, comments_per_post=50)


class FlattenTests(unittest.TestCase):
    def test_real_replies_carry_url_language_and_purchase_intent(self):
        c = top_result()["top_posts"][0]["top_comments"][0]
        self.assertTrue(c["url"].startswith("https://www.threads.com/@"))
        self.assertIn("purchase_intent", c)
        self.assertIn("language", c)

    def test_rows_one_per_comment_and_post_author_is_skipped(self):
        res = top_result()
        n = len(res["top_posts"][0]["top_comments"])
        rows = leads.rows_from_top_posts(res, "camp", "now")
        self.assertEqual(len(rows), n)
        self.assertEqual({r["campaign"] for r in rows}, {"camp"})
        self.assertTrue(all(r["profile_url"].endswith("@" + r["username"]) for r in rows))
        res["top_posts"][0]["author"] = rows[0]["username"]       # the author answering under their own post
        self.assertTrue(all(r["username"] != rows[0]["username"] for r in leads.rows_from_top_posts(res, "camp", "now")))

    def test_arguments_are_validated_before_any_spending(self):
        for bad in ({"campaign": "", "query": "x", "topic_tag": "", "days": 2}, {"campaign": "c", "query": "", "topic_tag": "", "days": 2},
                    {"campaign": "c", "query": "x", "topic_tag": "", "days": 0}):
            with self.assertRaises(ValueError, msg=bad):
                leads.collect_args(**bad)
        self.assertEqual(leads.collect_args("c", "x", "", 2)["coverage"], "full")       # words = real keyword search
        self.assertEqual(leads.collect_args("c", "", "Business", 2)["coverage"], "")


@needs_xlsx
class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sub" / "leads.xlsx"

    def sheet(self):
        return list(openpyxl.load_workbook(self.path)[store.SHEET].iter_rows(values_only=True))

    def test_creates_the_file_appends_and_skips_duplicates(self):
        r = store.append_rows(self.path, [row("ann", "u1"), row("bob", "u2")])
        self.assertEqual((r["added"], r["duplicates_skipped"], r["new_people"], r["total_rows"]), (2, 0, 2, 2))
        r = store.append_rows(self.path, [row("ann", "u1"), row("ann", "u3"), row("cy", "u4")])
        self.assertEqual((r["added"], r["duplicates_skipped"], r["new_people"], r["total_rows"]), (2, 1, 1, 4))
        self.assertEqual(self.sheet()[0], tuple(store.COLUMNS))
        self.assertEqual(len(self.sheet()), 5)

    def test_status_and_notes_follow_the_person_and_are_never_overwritten(self):
        store.append_rows(self.path, [row("Ann", "u1")])
        wb = openpyxl.load_workbook(self.path)
        ws = wb[store.SHEET]
        heads = {c.value: c.column for c in ws[1]}
        ws.cell(row=2, column=heads["status"], value="contacted")
        ws.cell(row=2, column=heads["notes"], value="met at a conference")
        wb.save(self.path)
        r = store.append_rows(self.path, [row("ann", "u2")])           # same person, other letter case
        self.assertEqual(r["status_inherited"], 1)
        rows = self.sheet()
        self.assertEqual([r[heads["status"] - 1] for r in rows[1:]], ["contacted", "contacted"])
        self.assertEqual(rows[1][heads["notes"] - 1], "met at a conference")

    def test_reordered_and_extra_columns_survive(self):
        store.append_rows(self.path, [row("ann", "u1")])
        wb = openpyxl.load_workbook(self.path)
        ws = wb[store.SHEET]
        ws.cell(row=1, column=ws.max_column + 1, value="my own column")
        ws.cell(row=2, column=ws.max_column, value="keep me")
        wb.save(self.path)
        store.append_rows(self.path, [row("bob", "u2")])
        rows = self.sheet()
        self.assertEqual(rows[0][-1], "my own column")
        self.assertEqual(rows[1][-1], "keep me")
        self.assertEqual(rows[2][1], "bob")

    def test_unwritable_target_goes_to_a_pending_file_and_says_so(self):
        store.append_rows(self.path, [row("ann", "u1")])
        with mock.patch.object(store.os, "replace", side_effect=PermissionError("locked")):
            r = store.append_rows(self.path, [row("bob", "u2")])
        self.assertTrue(r["wrote_fallback_file"])
        self.assertIn("pending", r["file"])
        self.assertTrue(Path(r["file"]).exists())
        self.assertEqual(len(self.sheet()), 2)                 # the original is untouched

    def test_summary(self):
        self.assertFalse(store.summary(self.path)["exists"])
        store.append_rows(self.path, [row("ann", "u1"), row("ann", "u2"), row("bob", "u3", campaign="d")])
        s = store.summary(self.path)
        self.assertEqual((s["rows"], s["unique_people"], s["by_campaign"]), (3, 2, {"c": 2, "d": 1}))

    def test_preflight_catches_problems_before_spending(self):
        store.preflight(self.path)                                  # creates the folder, no file yet
        self.path.write_text("not an excel file")
        with self.assertRaises(ValueError):
            store.preflight(self.path)
        with mock.patch.object(store, "_openpyxl", side_effect=ValueError("needs openpyxl")):
            with self.assertRaises(ValueError):
                store.preflight(self.path.with_name("other.xlsx"))


class ToolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = mock.patch.object(srv.settings, "LEADS_FILE", Path(tmp.name) / "leads.xlsx"); p.start(); self.addCleanup(p.stop)

    def test_registered_with_a_guarded_paid_tool_and_a_free_local_one(self):
        tools = {t.name: t for t in asyncio.run(common.build_server(["leads"]).list_tools())}
        self.assertEqual(set(tools), {"threads_leads_collect", "threads_leads_summary"})
        self.assertTrue(tools["threads_leads_collect"].annotations.open_world_hint)
        self.assertFalse(tools["threads_leads_summary"].annotations.open_world_hint)
        self.assertIn("TOOLSET leads", common.build_server(["leads"]).instructions)

    def test_nothing_runs_without_a_yes(self):
        with mock.patch("threads_mcp.gate.get_balance", return_value={"balance": 500}), \
                mock.patch.object(sc, "get_post_comments", side_effect=AssertionError("network!")), \
                mock.patch.object(ts, "search_posts", side_effect=AssertionError("network!")), \
                mock.patch.object(srv, "API_KEY", "k"), mock.patch.object(common, "API_KEY", "k"):
            r = srv.threads_leads_collect("c", 2, query="x")
        self.assertEqual(r["status"], "needs_confirmation")

    def test_bad_arguments_are_reported_without_a_balance_call(self):
        for kw in ({"campaign": "", "days": 2}, {"campaign": "c", "days": 0}, {"campaign": "c", "days": 2, "query": ""}):
            kw.setdefault("query", "x")
            r = srv.threads_leads_collect(**kw)
            self.assertFalse(r["success"], kw)

    def test_summary_is_free_and_local(self):
        self.assertFalse(srv.threads_leads_summary().get("exists", True))

    @needs_xlsx
    def test_collect_end_to_end_writes_the_file(self):
        with mock.patch.object(ts, "search_posts", FakeApi({"": [post("https://www.threads.com/@a/post/P", author="a", likes=9)]})), \
                mock.patch.object(sc, "get_post_comments", lambda k, u, **kw: load("post_comments")):
            r = leads.collect_leads("key", srv.settings.LEADS_FILE, "camp", query="x", topic_tag="", days=2, coverage="full",
                                    posts_limit=1, comments_per_post=50)
        self.assertGreater(r["added"], 0)
        self.assertEqual(r["posts_used"], 1)
        self.assertTrue(Path(r["file"]).exists())
        self.assertEqual(srv.threads_leads_summary()["by_campaign"], {"camp": r["added"]})


class NextStepsTests(unittest.TestCase):
    def test_offers_follow_the_result(self):
        from threads_mcp.next_steps import next_steps
        ok = " ".join(next_steps("threads_leads_collect", {"comments_found": 12, "file": "f"}, {"threads_enrich_authors"}))
        self.assertIn("purchase_intent", ok)
        self.assertIn("threads_enrich_authors", ok)
        self.assertNotIn("threads_enrich_authors", " ".join(next_steps("threads_leads_collect", {"comments_found": 12}, set())))
        self.assertIn("longer window", " ".join(next_steps("threads_leads_collect", {"comments_found": 0}, set())))
        self.assertIn("fallback file", " ".join(next_steps("threads_leads_collect", {"comments_found": 3, "wrote_fallback_file": True}, set())))
