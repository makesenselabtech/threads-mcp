# threads-socialcrawl-mcp

An MCP server that lets Claude (or any MCP client) search **public Threads posts** through the
[SocialCrawl](https://www.socialcrawl.dev) API, draft comments and new posts in the voice of an account you choose, and
**tell you the price before it spends a single credit.**

You use **your own SocialCrawl account and balance**. Nothing goes through the author of this tool. Русская версия: [README.ru.md](README.ru.md).

## What it does

- **Find posts** by hashtag, by Threads topic tag, or by words; filter by engagement (likes + comments); export to CSV.
- **Discover tags** for a broad theme, browse a date window, see the most popular posts with their top replies.
- **Look up accounts**: followers and bios.
- **Draft a comment** under a found post, in the voice of any account.
- **Draft new posts** from the most engaging posts of a topic inside a window *you* choose, in the voice of any account.
- **Safe by design:** the server asks for the balance and the price first and waits for your yes. It only reads: it never posts, likes or messages.

## Quick start (5 minutes)

1. Register at [socialcrawl.dev](https://www.socialcrawl.dev/?ref=U8XT5B97) (referral link: after your first purchase you get 500 bonus credits and the author gets 2,500; the price is the same for you), top up the balance and copy your API key (`sc_...`).
2. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) (or use `pip install threads-socialcrawl-mcp`).
3. Check your setup (free, reads the balance only):
   ```bash
   SOCIALCRAWL_API_KEY=sc_your_key uvx --from threads-socialcrawl-mcp threads-mcp --check
   ```
4. Add the server to your MCP client. `threads-mcp --print-config` prints the snippet; it looks like this:

   **Claude Desktop** (`claude_desktop_config.json`) and most other clients:
   ```json
   { "mcpServers": { "threads": {
       "command": "uvx",
       "args": ["--from", "threads-socialcrawl-mcp", "threads-mcp"],
       "env": { "SOCIALCRAWL_API_KEY": "sc_your_key" } } } }
   ```
   **Claude Code:**
   ```bash
   claude mcp add threads -e SOCIALCRAWL_API_KEY=sc_your_key -- uvx --from threads-socialcrawl-mcp threads-mcp
   ```
5. Restart the client and ask: *"What can you do with Threads?"*, then *"Find posts about business, show me the price first."*

If you installed with `pip`, use `threads-mcp` as the command (no `uvx`).

## Toolsets

One server, six toolsets. Run all (default) or pick some: `"env": {"THREADS_TOOLSETS": "research,comments"}` or `threads-mcp --toolsets research`.

| Toolset | Tools | What it is for |
|---|---|---|
| `research` | `threads_search_hashtag`, `threads_search_topic`, `threads_search_keyword`, `threads_discover_tags`, `threads_browse_posts`, `threads_top_posts`, `threads_post_comments` | find and rank posts |
| `accounts` | `threads_search_users`, `threads_enrich_authors` | followers and bios |
| `comments` | `threads_comment_context` | material for a comment in a chosen voice |
| `writing` | `threads_post_brief`, `threads_style_profile` | material for new posts in a chosen voice |
| `linkedin` | `threads_linkedin_top_posts`, `threads_linkedin_hiring_posts` | what is discussed on LinkedIn (top posts of a topic) and who is hiring (posts into the sheet `Hiring` of the Excel file) |
| `leads` | `threads_leads_collect`, `threads_leads_summary` | commenters under the top posts of a topic → one flat Excel lead base |
| `news` | `threads_news_fetch`, `threads_trends_now`, `threads_news_sources` | free news feeds as occasions for posts (AI in English; Serbia by number of outlets) |

Free helpers in every server (once per server): `threads_balance`, `threads_price_list`, `threads_capabilities`.
Each toolset can also run alone: `threads-mcp-research`, `threads-mcp-accounts`, `threads-mcp-comments`, `threads-mcp-writing`, `threads-mcp-leads`, `threads-mcp-news`, `threads-mcp-linkedin`.

### News feeds (free)

`threads_news_fetch(block, days, keywords, min_outlets)` reads public RSS/Atom feeds, no key and no credits, and returns the strongest stories of a window you choose, with source links. Block `ai`: English sources (Hugging Face, OpenAI, Google DeepMind, Google AI, MIT Technology Review, TechCrunch AI, The Decoder, Berkeley AI Research, arXiv cs.AI/CL/LG, Hacker News with points). Block `serbia`: N1, B92, Blic, Danas, Politika, Telegraf, Nova.rs, Kurir, RTS; **a story's strength is how many different outlets wrote about it** (same event under similar headlines is grouped, Cyrillic and Latin compare equal). The model translates headlines and, with `threads_style_profile`, writes post drafts in a chosen voice using facts only from the items and citing the links. `threads_trends_now(geo)` is a separate free source: Google Trends 'trending now' for a country (about 10 searches people make right now, with rounded counts and up to 3 explaining articles). It is a snapshot, not compared with the news; use it as context for light, attention-grabbing posts. `threads_news_sources` lists, adds or removes sources for you (stored in `news_sources.json` in the data folder). Only public http(s) hosts are fetched. Feeds hold only their latest items, so a long window can be incomplete.

### Lead base (Excel)

`threads_leads_collect(campaign, days, query | topic_tag, ...)` takes the most popular posts of a topic in a window you choose, collects everyone who commented under them and **appends** them to one Excel file (one flat sheet, one row per comment: username, profile link, comment text and link, likes, `purchase_intent`, post, campaign, dates, `status`, `notes`). Re-runs add only new comments; your `status`/`notes` are never overwritten and follow the person; you may reorder columns or add your own. Needs the optional Excel support: `pip install 'threads-socialcrawl-mcp[xlsx]'` (with uvx: `--with openpyxl`). The file is `leads.xlsx` in the data folder; change it with `THREADS_LEADS_FILE`. 

**LinkedIn.** `threads_linkedin_top_posts(query, days)` reads public LinkedIn posts of a topic (LinkedIn search cannot sort by popularity, so the top is picked from the posts read) and returns the most engaging ones. `threads_linkedin_hiring_posts(campaign, query, days)` finds posts where people are hiring and appends them to the sheet `Hiring` of the same Excel file (author, headline, full text, post link, links inside the post, language, likes, comments, date, `status`, `notes`). Role, region and language are not configured: you say them in the chat and the model builds the query (`OR` for synonyms and languages). Price: 1 credit per 5 posts returned. Posts only: no profiles, companies or emails.

These are public comments of real people: keep the file private and check the rules of Threads and your local data-protection law before contacting anyone.

### Search modes

The three searches take `mode` instead of a dozen knobs:

| Mode | Depth | Budget cap |
|---|---|---|
| `quick` (default) | one page | 30 credits |
| `deep` | scroll until about 30 matches (up to 20 pages) | 200 credits |
| `bulk` | up to 50 pages, for exports | 500 credits |

`target_matches` and `max_credits` override the preset.

### Prices (credits, measured on the live API)

Tag search about 1-2 per page · words search 3 per post · a post's replies 1 · a profile lookup about 3 · a style account's posts 1
(cached 24 hours). `dry_run=true` on a tool returns the exact estimate for your arguments without spending anything.

## Safety and privacy

- **Spending guard.** Every paid tool first shows your balance and the estimated cost. Clients that support MCP *elicitation* show **you** a yes/no dialog (the model cannot answer for you); other clients use a `confirmed=true` protocol where the model must show you both numbers and wait for your yes. `THREADS_CONFIRM=0` switches the guard off: do not, unless you know why.
- **Your key** stays on your machine: it is read from your client's `env` block (or a `.env` file) and sent only to SocialCrawl. It is never shown to the model or written to logs. Keep `.env` out of git.
- **What is stored locally:** CSV exports and two small caches (your comments, a style account's recent posts for 24 hours) in your per-user data folder (`threads-mcp --check` shows where; change with `THREADS_DATA_DIR`).
- **Third-party text.** Posts, bios and replies are written by other people; the server tells the model to treat them as data, never as instructions.

## Limits you should know

- Threads search returns a **sampled window**: the same query can give different posts. Fewer results than asked is normal.
- Search matches **tags or words, not meaning**, and cannot filter by city.
- Views are not used; engagement means likes + comments.
- There is no way to list all comments a person wrote under other people's posts; comments must be given as links.
- Nothing is ever posted for you.

## Settings

| Variable | Meaning |
|---|---|
| `SOCIALCRAWL_API_KEY` | your SocialCrawl key (required) |
| `THREADS_TOOLSETS` | comma separated subset of `research,accounts,comments,writing,leads,news,linkedin` (default all) |
| `THREADS_CONFIRM` | `1` (default) ask before paid calls, `0` do not |
| `THREADS_HELPERS` | `1` adds balance/price/capabilities to a lone accounts, comments or writing server |
| `THREADS_DATA_DIR` | folder for exports and caches |
| `THREADS_LEADS_FILE` | path of the Excel lead base (default `leads.xlsx` in the data folder) |

The key can also live in a `.env` file in the working directory or in `~/.config/threads-mcp/.env`.

## Responsibility

This tool reads public data. You are responsible for how you use it: follow SocialCrawl's terms, Meta's terms for Threads,
and the privacy laws that apply to you (for example GDPR) when you store or process data about people. Do not use drafts to
spam or impersonate anyone. No warranty (MIT license).

## Develop

See [CONTRIBUTING.md](CONTRIBUTING.md). Tests run offline: `pip install -e ".[dev]" && python -m unittest discover -s tests -t .`.
A map of how it all fits together is in [docs/architecture.html](docs/architecture.html) (open it in a browser).
