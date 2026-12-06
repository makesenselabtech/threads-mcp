# Contributing

## Set up

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -W error::ResourceWarning -m unittest discover -s tests -t .     # offline, no key, no credits
threads-mcp --check                                                      # needs SOCIALCRAWL_API_KEY; reads the balance (free)
```

## Rules that matter

- **Tests never touch the network.** The spending-guard tests install a trap that fails if a paid call is attempted. Keep it.
- **Spending.** A change that adds or alters a paid tool must go through `mcp_common.gated` (estimate, balance, confirmation). Add the tool to `tool_calls()` in `tests/test_gate.py`.
- **Real shapes beat invented ones.** Parsing tests use recorded API answers in `tests/fixtures/`. To re-record, call the endpoint once, then anonymise: replace usernames, display names, ids, links, media URLs and texts. Never commit a raw answer. Each recording costs credits: say so in the PR.
- **Descriptions are part of the interface.** Tool docstrings and `src/threads_mcp/instructions/*.md` are what the model reads; keep them true when behaviour changes.
- **Reading only.** The server never posts, likes or sends anything. Do not add that.

## Layout

See `src/threads_mcp/__init__.py`. A new tool goes into the toolset module it belongs to (`server_<toolset>.py`): `@TOOLSET.tool` for a paid tool (goes through the spending guard), `@TOOLSET.free` for a free local one, `@TOOLSET.free_remote` for a free one that reads the open web; a new toolset needs a module, an entry in `TOOLSET_MODULES`, an instruction file and a test in `tests/test_servers.py`.

## Releasing (maintainer)

```bash
python -m build && python -m twine check dist/*
python -m twine upload dist/*          # PyPI; or install from git: uvx --from git+<repo url> threads-mcp
```

Before the first public release add `[project.urls]` to `pyproject.toml` and put your repository address in the README.
If the package is not on PyPI, replace `uvx --from threads-socialcrawl-mcp threads-mcp` in the README with the git form.
