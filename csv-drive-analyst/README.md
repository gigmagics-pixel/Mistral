# CSV Drive Analyst

A conversational data analyst agent for CSV files in your Google Drive. You share a Drive link and ask questions in plain language; the agent answers with real numbers computed by fixed tools — no arbitrary code execution.

## How it works

1. You share a Google Drive link or file name in a session with the agent.
2. The agent uses the `google_drive_mcp` connector (as you, the session user) to find and download the CSV.
3. `load_csv` stores the content in the session's private sandbox workspace under a content-addressed `dataset_id` and returns a summary (rows, columns, types, preview).
4. `describe_columns`, `filter_rows` and `group_by_aggregate` compute in Python from the stored file and return real numbers.
5. Follow-ups in the same conversation reuse the same `dataset_id`; the data stays in the session sandbox until the session ends. You never re-share the file.

The model has no shell or file tools (`BashkitSandbox(access="none")`); only the four fixed tools can use the session workspace, so there is no arbitrary code execution. The in-process bash sandbox needs no Mistral Cloud sandbox or `cloud_user` role. Filters are structured conditions (column, operator, value), never code.

## Tools

| Tool | Purpose |
| --- | --- |
| `load_csv(csv_text, file_name)` | Store a CSV in the session and summarize it. Returns `dataset_id`. |
| `describe_columns(dataset_id)` | Column names, types, null counts, unique counts, samples. |
| `filter_rows(dataset_id, conditions, limit)` | Rows matching all conditions (eq, neq, gt, gte, lt, lte, contains, in), with the total match count. |
| `group_by_aggregate(dataset_id, group_by, aggregates)` | Per-group sum, avg, count, min, max, nunique. |

Limits: CSVs up to 8 MB; the file content passes through the conversation once at load time, so files under ~1 MB work best.

## Development

```bash
uv sync --frozen
uv run --env-file .env python main.py   # set MISTRAL_API_KEY in .env first
uv run pytest tests/ -q                 # unit tests of the fixed tools
uv run agents chat                      # local chat
```

## Deploy

From this directory, with the project committed and pushed:

```bash
uv run --env-file .env agents deploy
uv run --env-file .env agents chat csv-drive-analyst
```

The agent also runs in Vibe Code Web: start a session with the deployed agent `csv-drive-analyst`.

Requires: a Mistral plan with managed deployments (pay-as-you-go or Enterprise) and a workspace role with Workflows access. No `cloud_user` role is needed: the session workspace uses the in-process bash sandbox.
