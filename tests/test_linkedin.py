"""Offline tests of the LinkedIn toolset: flattening, ranking, the Hiring sheet, the tool wiring. No network, no credits.

The fixture follows the documented response shape of GET /v1/linkedin/search/posts (OpenAPI example); it is NOT a live recording."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import threads_mcp.client as client
import threads_mcp.leads_store as store
import threads_mcp.linkedin as li
import threads_mcp.mcp_common as common
import threads_mcp.server_linkedin as srv
from tests.test_leads import needs_xlsx, openpyxl

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "linkedin_search_posts.json").read_text(encoding="utf-8"))


def fake_search(calls=None, body=FIXTURE):
    def search(api_key, query, **kw):
        if calls is not None:
            calls.append({"query": query, **kw})
        return body
    return search


class FlattenAndRankTests(unittest.TestCase):
    def test_flatten_reads_the_documented_shape(self):
        p = li.flatten(FIXTURE["data"]["items"][0])
        self.assertEqual((p["author_name"], p["author_headline"], p["language"]), ("Ana", "Head of Talent", "en"))
        self.assertEqual(p["engagement"], 52)
        self.assertEqual(p["apply_links"], ["https://example.com/jobs/1", "https://example.com/apply"])   # strings and {url}
        self.assertTrue(p["is_job_post"])

    def test_missing_fields_do_not_break_it(self):
        p = li.flatten({"post": {"url": "u"}})
        self.assertEqual((p["text"], p["engagement"], p["apply_links"]), ("", 0, []))

    def test_top_ranks_by_engagement_drops_off_topic_and_duplicates(self):
        with mock.patch.object(li, "search_linkedin_posts", fake_search()):
            res = li.top_posts("k", "marketing", 3, posts_limit=10)
        urls = [p["url"][-3:] for p in res["top_posts"]]
        self.assertEqual(urls, ["001", "002", "004"])                 # the 350-like concert post is off-topic (relevance 0.2); the duplicate is gone
        self.assertEqual(res["dropped_off_topic_or_language"], 1)
        self.assertEqual(res["top_posts"][0]["engagement"], 52)

    def test_language_filter_and_window_arguments(self):
        calls = []
        with mock.patch.object(li, "search_linkedin_posts", fake_search(calls)):
            res = li.top_posts("k", "marketing", 7, languages="sr")
        self.assertEqual([p["language"] for p in res["top_posts"]], ["sr"])
        self.assertEqual(calls[0]["date_posted"], "past_week")
        self.assertTrue(calls[0]["since"] and calls[0]["until"])

    def test_hashtag_query_is_not_sorted_by_date(self):          # the API refuses that combination
        calls = []
        with mock.patch.object(li, "search_linkedin_posts", fake_search(calls)):
            li.top_posts("k", "#hiring", 3)
            li.top_posts("k", "hiring", 3)
        self.assertEqual([c["sort_by"] for c in calls], ["", "relevance"])

    def test_arguments_are_validated(self):
        for kw in ({"query": "", "days": 3}, {"query": "x", "days": 0}):
            with self.assertRaises(ValueError), mock.patch.object(li, "search_linkedin_posts", fake_search()):
                li.top_posts("k", **kw)
        with self.assertRaises(ValueError):
            li.estimate_linkedin(0, what="x")
        with self.assertRaises(ValueError):
            li.estimate_linkedin(201, what="x")

    def test_estimate_is_one_credit_per_five_posts(self):
        self.assertEqual(li.estimate_linkedin(50, what="x")["total"], {"min": 0, "typical": 10, "max": 10})
        self.assertEqual(li.estimate_linkedin(200, what="x")["total"]["max"], 40)
        self.assertEqual(li.estimate_linkedin(1, what="x")["total"]["max"], 1)

    def test_client_sends_only_what_is_set(self):
        seen = {}
        with mock.patch.object(client, "_call", lambda key, url, params: seen.update(url=url, params=params) or {"success": True}):
            client.search_linkedin_posts("k", "hiring", limit=20, content_type="jobs")
        self.assertTrue(seen["url"].endswith("/v1/linkedin/search/posts"))
        self.assertEqual((seen["params"]["query"], seen["params"]["limit"], seen["params"]["content_type"]), ("hiring", "20", "jobs"))
        with self.assertRaises(ValueError):
            client.search_linkedin_posts("k", "")


@needs_xlsx
class HiringSheetTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "leads.xlsx"

    def run_hiring(self, **kw):
        with mock.patch.object(li, "search_linkedin_posts", fake_search()):
            return li.hiring_posts("k", self.path, "marketing Serbia", "hiring", 3, **kw)

    def sheet(self, name="Hiring"):
        wb = openpyxl.load_workbook(self.path)
        return [[c.value for c in r] for r in wb[name].iter_rows()]

    def test_rows_land_on_the_hiring_sheet_and_a_rerun_adds_nothing(self):
        first = self.run_hiring()
        self.assertEqual((first["added"], first["sheet"]), (4, "Hiring"))                    # 5 rows, one duplicate
        rows = self.sheet()
        self.assertEqual(rows[0], store.HIRING_COLUMNS)
        head = dict(zip(rows[0], rows[1], strict=False))
        self.assertEqual(head["author_name"], "Ana")
        self.assertIn("https://example.com/apply", head["apply_links"])
        again = self.run_hiring()
        self.assertEqual((again["added"], again["duplicates_skipped"]), (0, 4))
        self.assertEqual(len(self.sheet()), 5)

    def test_user_columns_survive_and_leads_sheet_is_untouched(self):
        self.run_hiring()
        wb = openpyxl.load_workbook(self.path)
        ws = wb["Hiring"]
        col = store.HIRING_COLUMNS.index("status") + 1
        ws.cell(row=2, column=col, value="contacted")
        wb.save(self.path)
        self.run_hiring()
        self.assertEqual(self.sheet()[1][col - 1], "contacted")
        self.assertEqual(self.sheet("Leads"), [store.COLUMNS])                               # no lead rows were touched

    def test_post_text_cannot_become_a_formula(self):
        self.run_hiring()
        texts = [dict(zip(self.sheet()[0], r, strict=False))["post_text"] for r in self.sheet()[1:]]
        evil = next(t for t in texts if "HYPERLINK" in t)
        self.assertTrue(evil.startswith("'="))

    def test_language_filter(self):
        res = self.run_hiring(languages="sr")
        self.assertEqual((res["added"], res["dropped_by_language"]), (1, 3))

    def test_old_file_without_the_hiring_sheet_gets_one(self):
        wb = openpyxl.Workbook()
        wb.active.title = "Leads"
        wb.active.append(store.COLUMNS)
        wb.save(self.path)
        self.assertEqual(self.run_hiring()["added"], 4)
        self.assertEqual(store.summary(self.path)["hiring_posts"], 4)

    def test_campaign_is_required(self):
        with self.assertRaises(ValueError), mock.patch.object(li, "search_linkedin_posts", fake_search()):
            li.hiring_posts("k", self.path, " ", "hiring", 3)


@needs_xlsx
class ToolTests(unittest.TestCase):
    def test_paid_tools_ask_before_spending_and_run_nothing(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(srv.settings, "LEADS_FILE", Path(d) / "l.xlsx"), \
                mock.patch.object(li, "search_linkedin_posts", side_effect=AssertionError("paid call before the yes")), \
                mock.patch("threads_mcp.gate.get_balance", lambda k: {"balance": 500, "credits_per_day": 5, "days_left": 100}):
            top = srv.threads_linkedin_top_posts("ai", 3)
            hire = srv.threads_linkedin_hiring_posts("c", "hiring", 3)
        for r, cost in ((top, 10), (hire, 10)):
            self.assertEqual(r["status"], "needs_confirmation")
            self.assertEqual((r["credits_balance"], r["estimate"]["max"]), (500, cost))

    def test_max_credits_ceiling_refuses_before_asking(self):
        r = srv.threads_linkedin_top_posts("ai", 3, candidates=200, max_credits=10, dry_run=True)
        self.assertFalse(r["success"])

    def test_toolset_is_registered_and_confirmed_run_attaches_next_steps(self):
        self.assertIn("linkedin", common.TOOLSET_MODULES)
        with mock.patch.object(li, "search_linkedin_posts", fake_search()), mock.patch.object(srv, "API_KEY", "k"), \
                mock.patch.object(common, "AVAILABLE", {"threads_style_profile"}):
            r = srv.threads_linkedin_top_posts("marketing", 3, confirmed=True)
        self.assertEqual(len(r["top_posts"]), 3)
        self.assertTrue(r["next_steps"])


if __name__ == "__main__":
    unittest.main()
