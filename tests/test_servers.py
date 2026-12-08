import asyncio
import unittest
from unittest import mock

import threads_mcp.mcp_common as common
import threads_mcp.server_research as res
from threads_mcp.help import capabilities
from threads_mcp.next_steps import next_steps
from threads_mcp.plan import SEARCH_MODES, apply_mode

FREE = {"threads_balance", "threads_price_list", "threads_capabilities"}
OWN = {
    "research": {"threads_search_hashtag", "threads_search_topic", "threads_search_keyword", "threads_discover_tags",
                 "threads_browse_posts", "threads_top_posts", "threads_post_comments"},
    "accounts": {"threads_search_users", "threads_enrich_authors"},
    "comments": {"threads_comment_context"},
    "writing": {"threads_post_brief", "threads_style_profile"},
    "leads": {"threads_leads_collect", "threads_leads_summary"},
    "news": {"threads_news_fetch", "threads_news_sources", "threads_trends_now"},
    "linkedin": {"threads_linkedin_top_posts", "threads_linkedin_hiring_posts"},
}


def tools(toolsets=None):
    return {t.name: t for t in asyncio.run(common.build_server(toolsets).list_tools())}


class ToolsetTests(unittest.TestCase):
    def test_each_toolset_alone(self):
        self.assertEqual(set(tools(["research"])), OWN["research"] | FREE)          # helpers come with research
        self.assertEqual(set(tools(["accounts"])), OWN["accounts"])                  # no duplicates when run alone
        self.assertEqual(set(tools(["comments"])), OWN["comments"])
        self.assertEqual(set(tools(["writing"])), OWN["writing"])
        self.assertEqual(set(tools(["leads"])), OWN["leads"])
        self.assertEqual(set(tools(["news"])), OWN["news"])
        self.assertEqual(set(tools(["linkedin"])), OWN["linkedin"])

    def test_all_toolsets_in_one_server_have_helpers_once(self):
        names = list(tools())
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), FREE | OWN["research"] | OWN["accounts"] | OWN["comments"] | OWN["writing"] | OWN["leads"] | OWN["news"] | OWN["linkedin"])

    def test_unknown_toolset_is_refused(self):
        with self.assertRaises(ValueError):
            common.build_server(["nope"])

    def test_instructions_carry_money_rule_and_only_the_connected_toolsets(self):
        text = common.build_server(["comments"]).instructions
        self.assertIn("MONEY RULE", text)
        self.assertIn("TOOLSET comments", text)
        self.assertNotIn("TOOLSET research", text)
        self.assertIn("TOOLSET research", common.build_server().instructions)

    def test_available_follows_the_built_server(self):
        common.build_server(["accounts"])
        self.assertEqual(common.AVAILABLE, OWN["accounts"])

    def test_annotations_are_set_and_say_paid_tools_are_not_destructive(self):
        for name, t in tools().items():
            a = t.annotations
            self.assertTrue(a.read_only_hint and a.destructive_hint is False, name)
        self.assertTrue(tools()["threads_search_topic"].annotations.open_world_hint)
        self.assertFalse(tools()["threads_price_list"].annotations.open_world_hint)

    def test_search_tools_expose_only_a_few_arguments(self):
        for name in ("threads_search_hashtag", "threads_search_topic", "threads_search_keyword"):
            props = set(tools()[name].input_schema["properties"])
            self.assertIn("mode", props)
            self.assertLessEqual(len(props), 13, name)
            self.assertFalse(props & {"max_pages", "limit", "coverage", "compact", "min_likes", "top_authors"}, name)
        self.assertNotIn("ctx", tools()["threads_search_topic"].input_schema["properties"])

    def test_capabilities_are_scoped_and_name_missing_toolsets(self):
        c = capabilities("", ["comments"])
        self.assertEqual(set(c["can"]), {"comments"})
        self.assertIn("research", c["not_connected_here"]["toolsets"])
        self.assertNotIn("comments", c["not_connected_here"]["toolsets"])
        self.assertNotIn("not_connected_here", capabilities("", ["research", "accounts", "comments", "writing", "leads", "news", "linkedin"]))
        self.assertEqual(set(capabilities()["can"]), {"search", "comments", "authors", "writing", "leads", "news", "linkedin"})


class ModeTests(unittest.TestCase):
    def test_presets_and_overrides(self):
        self.assertEqual(apply_mode("quick")["max_pages"], 1)
        self.assertEqual(apply_mode("deep")["target_matches"], 30)
        self.assertEqual(apply_mode("bulk")["max_pages"], 50)
        self.assertEqual(apply_mode("quick", target_matches=12)["max_pages"], 0)      # auto depth for a target
        self.assertEqual(apply_mode("bulk", target_matches=12)["max_pages"], 50)
        self.assertEqual(apply_mode("deep", max_credits=77)["max_credits"], 77)
        self.assertEqual(apply_mode("")["max_credits"], SEARCH_MODES["quick"]["max_credits"])

    def test_bad_input(self):
        for bad in ({"mode": "wild"}, {"mode": "quick", "target_matches": -1}, {"mode": "quick", "max_credits": -5}):
            with self.assertRaises(ValueError):
                apply_mode(**bad)

    def test_bad_mode_becomes_an_error_payload_not_a_crash(self):
        with mock.patch.object(common, "API_KEY", "k"):
            reply = res.threads_search_topic(topic_tag="x", mode="wild", dry_run=True)
        self.assertFalse(reply["success"])


class ElicitationTests(unittest.TestCase):
    """The wrapper asks the user's client instead of trusting the model's confirmed flag."""

    HELD = {"status": "needs_confirmation", "ask_the_user": "Balance 100, cost 5. Run?"}

    def make(self, action="accept", run=True, can_elicit=True, elicit_error=None):
        calls = []

        def fn(x: int = 1, confirmed: bool = False):
            calls.append(confirmed)
            return {"ran": True} if confirmed else dict(self.HELD)

        ctx = mock.Mock()
        ctx.client_capabilities = mock.Mock(elicitation=object() if can_elicit else None)
        answer = mock.Mock(action=action, data=mock.Mock(run=run))
        ctx.elicit = mock.AsyncMock(side_effect=elicit_error, return_value=answer)
        return common.with_elicitation(fn), ctx, calls

    def run_(self, wrapper, ctx, **kw):
        return asyncio.run(wrapper(ctx=ctx, **kw))

    def test_accept_runs_the_call_and_ignores_the_models_flag(self):
        w, ctx, calls = self.make()
        self.assertEqual(self.run_(w, ctx, confirmed=True), {"ran": True})
        self.assertEqual(calls, [False, True])               # the first run was forced unconfirmed
        ctx.elicit.assert_awaited_once()

    def test_decline_and_cancel_spend_nothing(self):
        for action in ("decline", "cancel"):
            w, ctx, calls = self.make(action=action)
            reply = self.run_(w, ctx, confirmed=True)
            self.assertEqual(reply["status"], "declined"); self.assertEqual(calls, [False])

    def test_accept_with_run_false_is_a_no(self):
        w, ctx, calls = self.make(run=False)
        self.assertEqual(self.run_(w, ctx)["status"], "declined"); self.assertEqual(calls, [False])

    def test_client_without_elicitation_keeps_the_flag_protocol(self):
        w, ctx, calls = self.make(can_elicit=False)
        self.assertEqual(self.run_(w, ctx)["status"], "needs_confirmation")
        self.assertEqual(self.run_(w, ctx, confirmed=True), {"ran": True})
        ctx.elicit.assert_not_awaited()

    def test_failing_elicitation_falls_back_to_the_held_reply(self):
        w, ctx, calls = self.make(elicit_error=RuntimeError("client broke"))
        self.assertEqual(self.run_(w, ctx, confirmed=True)["status"], "needs_confirmation")
        self.assertEqual(calls, [False])

    def test_no_context_means_plain_call(self):
        w, _ctx, calls = self.make()
        self.assertEqual(asyncio.run(w(confirmed=True)), {"ran": True}); self.assertEqual(calls, [True])

    def test_dry_run_style_replies_pass_through_without_asking(self):
        def fn(confirmed: bool = False, dry_run: bool = False):
            return {"dry_run": True}
        ctx = mock.Mock(); ctx.client_capabilities = mock.Mock(elicitation=object()); ctx.elicit = mock.AsyncMock()
        self.assertEqual(asyncio.run(common.with_elicitation(fn)(ctx=ctx, dry_run=True)), {"dry_run": True})
        ctx.elicit.assert_not_awaited()


class NextStepsScopeTests(unittest.TestCase):
    def test_sibling_options_are_left_out_when_not_available(self):
        result = {"summary": {"posts_matched": 5}}
        alone = " ".join(next_steps("threads_search_topic", result, {"threads_search_topic"}))
        self.assertNotIn("threads_comment_context", alone)
        self.assertNotIn("threads_enrich_authors", alone)
        everything = " ".join(next_steps("threads_search_topic", result))
        self.assertIn("threads_comment_context", everything)


if __name__ == "__main__":
    unittest.main()
