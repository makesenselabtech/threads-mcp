"""
Threads MCP server and Python API built on the SocialCrawl API (public Threads data).

    cli.py          the `threads-mcp` command (server, --check, --print-config)
    mcp_common.py   shared base: spending-guard path, user confirmation, annotations, server factory
    server_*.py     the seven toolsets (research, accounts, comments, writing, leads, news, linkedin): only their own tools
    instructions/   what the server tells the model (common rules + one file per toolset)
    settings.py     API key, endpoints, timeouts, data folder
    transport.py    GET with 429 retries and background-job polling
    client.py       one function per API endpoint
    gate.py         spending guard: balance + estimate before any paid call
    plan.py, posts.py, costs.py, search.py, scenarios.py, style.py, writing.py   the logic
    leads.py, leads_store.py   the Excel lead base (sheets Leads and Hiring);  linkedin.py   LinkedIn top and hiring posts;  news.py   RSS news feeds and Google Trends
    help.py, next_steps.py   capabilities facts and the follow-up options in every paid result
"""
