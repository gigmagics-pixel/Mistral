# Mistral agents

Two Agents SDK projects, each deployable as a managed agent on Mistral Cloud:

| Project | Agent | What it does |
| --- | --- | --- |
| `csv-drive-analyst/` | `csv-drive-analyst` | Conversational data analyst for CSV files in Google Drive: fixed tools to load a file, describe its columns, filter rows and compute group-by aggregates. No arbitrary code execution; follow-ups reuse the loaded file for the whole session. |
| `editorial-desk/` | `kaleidoscope-editorial-desk` | Bilingual Tamil/English editorial agent: the Kaleidoscope Editorial Desk master prompt plus the 94 house-rule files (Registry skill `kaleidoscope-editorial-desk-house-rules`), web search for fact-checking, and a sandbox code tool. |

## Prerequisites

- A Mistral plan with managed deployments (pay-as-you-go or Enterprise).
- A Mistral API key (`MISTRAL_API_KEY`) whose user has a workspace role with Workflows access (Developer or Workspace Contributor). The editorial agent also needs the `cloud_user` (Mistral Cloud User) role for its Mistral Cloud sandbox; the CSV agent needs no sandbox at all (datasets live in the worker's memory).
- GitHub connected in Mistral Studio, and the Mistral GitHub App installed on this repository, so managed deployments can build from a pushed commit.
- For the CSV agent: the `google_drive_mcp` connector connected by each session user (it acts on their behalf).
- For the editorial agent: the Registry skill `kaleidoscope-editorial-desk-house-rules` shared with the workspace (done), and the "Editorial Desk house rules" Library for Vibe chat use.

## Deploy

Each project is self-contained (its own `Dockerfile`, `uv.lock` and `mistral.json`). Commit and push, then deploy from the project directory:

```bash
cd csv-drive-analyst && uv run --env-file .env agents deploy
cd ../editorial-desk && uv run --env-file .env agents deploy
```

## Interact through Vibe

Once deployed, both agents are reachable by name:

- **Vibe Code Web**: start a session with the deployed agent (`csv-drive-analyst` or `kaleidoscope-editorial-desk`).
- **Terminal**: `uv run --env-file .env agents chat csv-drive-analyst` (or `kaleidoscope-editorial-desk`).
- **From code**: `agents.Agent.load_from(agent_name="csv-drive-analyst")`.

Sessions are durable: follow-ups keep the conversation and, for the CSV agent, the loaded dataset for the session's lifetime (24 h idle / 24 h total defaults).

## Tests

```bash
cd csv-drive-analyst && uv run pytest tests/ -q
```

The editorial agent's six acceptance tests are listed in `editorial-desk/README.md`; they run manually in a session with the deployed agent (automated evaluations need an Enterprise organization).
