# Changelog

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
