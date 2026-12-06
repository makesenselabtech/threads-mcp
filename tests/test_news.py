"""Offline tests of the news feeds: parsing recorded real feeds, grouping the same story across outlets and scripts,
the window / keyword / outlet filters, failure isolation, source editing and the URL safety rules. No network."""

import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import threads_mcp.mcp_common as common
import threads_mcp.news as news
import threads_mcp.server_news as srv
from threads_mcp.next_steps import next_steps

FIX = Path(__file__).parent / "fixtures"


def fixture(name):
    return (FIX / f"feed_{name}.xml").read_text(encoding="utf-8")


def item(source, title, day="2026-12-06", points=None, summary=""):
    return {"title": title, "summary": summary, "url": f"https://x.test/{abs(hash((source, title)))}", "source": source, "kind": "news",
            "published": datetime.fromisoformat(day + "T10:00:00+00:00"), "points": points}


class ParseTests(unittest.TestCase):
    def test_real_feeds_rss_cyrillic_atom_and_hn_points(self):
        for name in ("politika", "b92", "hn", "arxiv"):
            items = news.parse_feed(fixture(name))
            self.assertEqual(len(items), 3, name)
            for i in items:
                self.assertTrue(i["title"] and i["url"].startswith("http") and i["published"].tzinfo, name)
        self.assertRegex(news.parse_feed(fixture("politika"))[0]["title"], "[А-Яа-я]")       # Cyrillic kept as is
        self.assertEqual(news.parse_feed(fixture("hn"))[0]["points"], 0)                       # "Points: 0" is read
        self.assertNotIn("<", news.parse_feed(fixture("b92"))[0]["summary"])                   # no markup left
        self.assertIn("\"", news.parse_feed(fixture("b92"))[0]["title"])                       # entities decoded

    def test_xml_entities_are_refused(self):
        with self.assertRaises(ValueError):
            news.parse_feed('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss><channel><item><title>&a;</title></item></channel></rss>')


class GroupingTests(unittest.TestCase):
    def test_same_event_in_cyrillic_and_latin_is_one_story(self):
        a = item("RTS", "Зорана Михајловић предала потписе за кандидатуру за председничке изборе")
        b = item("N1", "Zorana Mihajlović predala potpise za kandidaturu za predsedničke izbore")
        c = item("B92", "Nemačka - Srbija: Naše devojke protiv favorita u drugoj rundi Evropskog prvenstva")
        groups = news.group([a, b, c])
        self.assertEqual(sorted(len(g) for g in groups), [1, 2])

    def test_one_outlet_is_never_merged_with_itself(self):
        a, b = item("N1", "Vlada usvojila novi budžet za sledeću godinu"), item("N1", "Vlada usvojila novi budžet za sledeću godinu, detalji")
        self.assertEqual(len(news.group([a, b])), 2)

    def test_normalize_transliterates_and_strips_diacritics(self):
        self.assertEqual(news.normalize("Ђорђе Јовановић ШЋЧŽ đ"), "djordje jovanovic scczh dj".replace("czh", "cz"))
        self.assertEqual(news.stems("Вучић и Vučić"), news.stems("Vučić i Вучић"))


class FetchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = mock.patch.object(news.settings, "DATA_DIR", Path(tmp.name)); p.start(); self.addCleanup(p.stop)
        self.feeds = {"https://a.test/f": fixture("b92"), "https://b.test/f": fixture("politika"), "https://c.test/f": fixture("hn")}
        self.blocks = {"serbia": [{"name": "B92", "url": "https://a.test/f"}, {"name": "Politika", "url": "https://b.test/f"}],
                       "ai": [{"name": "HN", "url": "https://c.test/f", "keywords": ["ai", "hiring"]}, {"name": "Broken", "url": "https://d.test/f"}]}
        for target, repl in ((news, "load_sources"), ):
            p = mock.patch.object(target, repl, return_value=self.blocks); p.start(); self.addCleanup(p.stop)
        def fake_get(url):
            if url not in self.feeds:
                raise TimeoutError("no answer")
            return self.feeds[url]
        p = mock.patch.object(news, "_get", fake_get); p.start(); self.addCleanup(p.stop)

    def test_window_min_outlets_and_defaults(self):
        r = news.fetch_news("serbia", 1, end_date="2026-12-06", min_outlets=1)
        self.assertEqual(r["date_window"]["start_date"], "2026-12-06")
        self.assertEqual(r["stories_found"], 6)                                       # nothing merges: 3 + 3 different events
        self.assertEqual(news.fetch_news("serbia", 1, end_date="2026-12-06")["stories_found"], 0)   # block default: at least 2 outlets
        self.assertEqual(news.fetch_news("serbia", 1, end_date="2026-12-01", min_outlets=1)["stories_found"], 0)

    def test_failed_source_is_reported_and_the_rest_is_kept(self):
        r = news.fetch_news("ai", 1, end_date="2026-12-06")
        self.assertEqual(r["sources_failed"][0]["source"], "Broken")
        self.assertEqual({s["source"] for s in r["sources_read"]}, {"HN"})
        self.assertGreaterEqual(r["stories_found"], 1)
        self.assertEqual(r["stories"][0]["hn_points"], None)                           # 0 points = not a signal

    def test_keywords_filter_in_any_script(self):
        r = news.fetch_news("serbia", 1, end_date="2026-12-06", min_outlets=1, keywords="rik, žena")
        titles = " ".join(s["headline"] for s in r["stories"])
        self.assertIn("RIK", titles)
        self.assertEqual(news.fetch_news("serbia", 1, end_date="2026-12-06", min_outlets=1, keywords="zzzz")["stories_found"], 0)
        cyr = news.fetch_news("serbia", 1, end_date="2026-12-06", min_outlets=1, keywords="женска")   # Cyrillic query finds the Cyrillic headline
        self.assertGreaterEqual(cyr["stories_found"], 1)

    def test_ranking_prefers_more_outlets_then_points(self):
        blocks = {"x": [{"name": "A", "url": "https://a.test/f"}, {"name": "B", "url": "https://b.test/f"}, {"name": "C", "url": "https://c.test/f"}]}
        feeds = {}
        def rss(*pairs):
            return "<rss><channel>" + "".join(f"<item><title>{t}</title><link>https://s.test/{i}</link><pubDate>Sun, 06 Dec 2026 10:00:00 +0000</pubDate><description>{d}</description></item>" for i, (t, d) in enumerate(pairs)) + "</channel></rss>"
        feeds["https://a.test/f"] = rss(("Lonely quantum computing record broken today", "Points: 900"), ("Parliament approves budget reform package", ""))
        feeds["https://b.test/f"] = rss(("Parliament approves the budget reform package", ""))
        feeds["https://c.test/f"] = rss(("Budget reform package approved by parliament", ""))
        with mock.patch.object(news, "load_sources", return_value=blocks), mock.patch.object(news, "_get", lambda u: feeds[u]):
            r = news.fetch_news("x", 1, end_date="2026-12-06")
        self.assertEqual([s["outlets"] for s in r["stories"]], [3, 1])
        self.assertEqual(r["stories"][1]["hn_points"], 900)

    def test_per_source_cap_and_arguments(self):
        many = "<rss><channel>" + "".join(f"<item><title>Story number {i} about topic{i} unique{i}</title><link>https://s.test/{i}</link><pubDate>Sun, 06 Dec 2026 {10 + i % 10}:00:00 +0000</pubDate></item>" for i in range(40)) + "</channel></rss>"
        with mock.patch.object(news, "load_sources", return_value={"x": [{"name": "A", "url": "https://a.test/f"}]}), mock.patch.object(news, "_get", lambda u: many):
            r = news.fetch_news("x", 1, end_date="2026-12-06", limit=100)
        self.assertEqual(r["stories_found"], news.PER_SOURCE_CAP)
        for bad in ({"block": "nope", "days": 1}, {"block": "ai", "days": 0}):
            with self.assertRaises(ValueError):
                news.fetch_news(**bad)


class SourceFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = mock.patch.object(news.settings, "DATA_DIR", Path(tmp.name)); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(news, "check_public_url"); p.start(); self.addCleanup(p.stop)

    def test_defaults_are_the_two_blocks(self):
        blocks = news.load_sources()
        self.assertEqual(set(blocks), {"ai", "serbia"})
        self.assertTrue(all(s["url"].startswith("https://") for lst in blocks.values() for s in lst))

    def test_add_remove_default_and_remove_added(self):
        news.edit_sources(add_block="serbia", add_name="Mine", add_url="https://mine.test/rss")
        self.assertIn("Mine", [s["name"] for s in news.load_sources()["serbia"]])
        news.edit_sources(remove_block="serbia", remove_name="Kurir")
        names = [s["name"] for s in news.load_sources()["serbia"]]
        self.assertNotIn("Kurir", names)
        news.edit_sources(remove_block="serbia", remove_name="Mine")
        self.assertNotIn("Mine", [s["name"] for s in news.load_sources()["serbia"]])
        self.assertEqual(json.loads(news.sources_file().read_text())["disabled"], [{"block": "serbia", "name": "Kurir"}])
        for bad in ({"add_name": "x"}, {"remove_name": "x"}, {"remove_block": "ai", "remove_name": "Nonexistent"}):
            with self.assertRaises(ValueError, msg=bad):
                news.edit_sources(**bad)

    def test_broken_user_file_is_reported(self):
        news.sources_file().write_text("{not json")
        with self.assertRaises(ValueError):
            news.load_sources()


class UrlSafetyTests(unittest.TestCase):
    def test_non_public_and_non_http_are_refused(self):
        for url in ("http://127.0.0.1/x", "http://10.0.0.5/x", "http://169.254.169.254/latest", "http://[::1]/x", "file:///etc/passwd", "ftp://example.com/x", "http:///nohost"):
            with self.assertRaises(ValueError, msg=url):
                news.check_public_url(url)
        news.check_public_url("https://93.184.216.34/feed")           # a public literal address passes (no DNS needed)

    def test_redirect_to_a_private_address_is_refused(self):
        class Resp:
            is_redirect = True
            status_code = 302
            headers = {"Location": "http://127.0.0.1/secret"}
            def close(self): pass
        with mock.patch.object(news, "check_public_url", wraps=news.check_public_url), mock.patch.object(news.requests, "get", return_value=Resp()):
            with self.assertRaises(ValueError):
                news._get("https://93.184.216.34/feed")


class ToolTests(unittest.TestCase):
    def test_registered_free_and_open_world(self):
        tools = {t.name: t for t in asyncio.run(common.build_server(["news"]).list_tools())}
        self.assertEqual(set(tools), {"threads_news_fetch", "threads_news_sources", "threads_trends_now"})
        self.assertTrue(tools["threads_trends_now"].annotations.open_world_hint)
        self.assertTrue(tools["threads_news_fetch"].annotations.open_world_hint)
        self.assertFalse(tools["threads_news_sources"].annotations.open_world_hint)
        self.assertIn("TOOLSET news", common.build_server(["news"]).instructions)

    def test_fetch_tool_attaches_next_steps_and_reports_errors(self):
        r = srv.threads_news_fetch("nope", 1)
        self.assertFalse(r["success"])
        r = srv.threads_news_fetch("ai", 0)
        self.assertFalse(r["success"])
        fake = {"stories_found": 2, "stories": [], "sources_failed": [{"source": "x", "error": "e"}]}
        with mock.patch.object(srv.news, "fetch_news", return_value=fake):
            out = srv.threads_news_fetch("ai", 1)
        text = " ".join(out["next_steps"])
        self.assertIn("sources_failed", text)

    def test_next_steps_offer_only_what_is_connected(self):
        ok = " ".join(next_steps("threads_news_fetch", {"stories_found": 3}, {"threads_style_profile", "threads_post_brief"}))
        self.assertIn("threads_style_profile", ok)
        self.assertIn("threads_post_brief", ok)
        none = " ".join(next_steps("threads_news_fetch", {"stories_found": 3}, set()))
        self.assertNotIn("threads_style_profile", none)
        self.assertIn("longer window", " ".join(next_steps("threads_news_fetch", {"stories_found": 0}, set())))


class TrendsTests(unittest.TestCase):
    def test_real_trends_feed_is_parsed(self):
        trends = news.parse_trends(fixture("trends_rs"))
        self.assertEqual(len(trends), 3)
        for t in trends:
            self.assertTrue(t["query"] and t["started"])
        self.assertIsInstance(trends[0]["approx_searches"], int)
        self.assertTrue(any(t["news"] for t in trends))
        linked = next(t for t in trends if t["news"])
        self.assertTrue(linked["news"][0]["url"].startswith("http"))
        self.assertIn("title", linked["news"][0])

    def test_fetch_sorts_busiest_first_and_validates_geo(self):
        with mock.patch.object(news, "_get", return_value=fixture("trends_rs")) as get:
            r = news.fetch_trends("rs", limit=2)
        self.assertIn("geo=RS", get.call_args[0][0])
        self.assertEqual(len(r["trends"]), 2)
        counts = [t["approx_searches"] or 0 for t in r["trends"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        for bad in ("", "SRB", "R1", "../x", "RS&x=1"):
            with self.assertRaises(ValueError, msg=bad):
                news.fetch_trends(bad)

    def test_tool_attaches_next_steps_and_reports_errors(self):
        self.assertFalse(srv.threads_trends_now("nope")["success"])
        with mock.patch.object(news, "_get", return_value=fixture("trends_rs")):
            out = srv.threads_trends_now("RS")
        self.assertIn("snapshot", " ".join(out["next_steps"]))
        self.assertEqual(out["trends_found"], 3)
        self.assertNotIn("threads_style_profile", " ".join(next_steps("threads_trends_now", {"trends_found": 3}, set())))
