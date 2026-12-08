# Changelog

## Unreleased

- New toolset `linkedin` (LinkedIn posts through SocialCrawl `search/posts`, 1 credit per 5 posts): `threads_linkedin_top_posts` (what is discussed: the top is ranked here by likes + comments, off-topic rows dropped with the free relevance score) and `threads_linkedin_hiring_posts` (posts where people are hiring, appended to the new sheet `Hiring` of the same Excel file; role, region and language come from the chat via the query and `languages`). Posts only, no profiles.
- Excel file: new sheet `Hiring` (files from 0.3.0 get it on the next write); post text is neutralised against spreadsheet formulas on both sheets; `threads_leads_summary` also reports the hiring rows.

## 0.3.0

- New toolset `leads`: `threads_leads_collect` collects the commenters under the top posts of a topic (window set by the user) into ONE flat Excel lead base (one row per comment, `campaign` column, comment link, `purchase_intent`, `status`, `notes`); `threads_leads_summary` (free). Re-runs append only; user status/notes are kept and follow the person; unwritable file falls back to a `*.pending-*.xlsx`. Optional dependency: `pip install 'threads-socialcrawl-mcp[xlsx]'`. File path: `THREADS_LEADS_FILE`.
- New toolset `news` (free, no key): `threads_news_fetch` reads public RSS/Atom feeds and returns the strongest stories of a window the user sets; block `ai` (English: lab blogs, tech press, arXiv, Hacker News with points) and block `serbia` (Serbian outlets, strength = number of different outlets covering the event, Cyrillic and Latin compared equally); `threads_news_sources` lists, adds and removes sources (user file `news_sources.json`). Only public http(s) hosts are fetched (private addresses refused, also on redirects).
- `threads_trends_now(geo)` (news toolset, free): Google Trends 'trending now' for a country as a SEPARATE source for light, attention-grabbing posts (snapshot of now, about 10 queries with rounded counts and up to 3 explaining articles; not compared with the news).
- Replies in `threads_top_posts` now carry the comment link, language and `purchase_intent`.
- Toolsets can have free local tools (no spending guard).
- Removed leftover dead `main()` functions from the server modules.

## 0.2.0

- One server with four toolsets: `research` (find posts), `accounts`, `comments`, `writing`; any subset via `THREADS_TOOLSETS` or `--toolsets`.
- Search by hashtag, by Threads topic tag and by words with three modes (`quick`, `deep`, `bulk`) instead of a dozen parameters.
- Spending guard: balance + estimate before every paid call; confirmation by the user's own client (MCP elicitation) where supported, `confirmed=true` protocol elsewhere.
- `threads_post_brief`, `threads_style_profile`: material for new posts from the top posts of a window the user chooses, in a chosen account's voice.
- `threads_comment_context`: material for a comment in a chosen account's voice.
- `threads_capabilities` and `next_steps` in every paid result, so the model explains limits and offers follow-ups.
- `threads-mcp --check` (setup report, free) and `--print-config`.
- Files (CSV exports, caches) go to a per-user data folder (`THREADS_DATA_DIR` to change), not into the package.
- Tests run on recorded, anonymised real API answers.

## 0.1.0

- First private version: search tools and the spending guard.
