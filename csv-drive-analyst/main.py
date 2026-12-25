import base64
import hashlib
import json
import re
from io import BytesIO
from typing import Annotated, Any, Literal

import pandas as pd
from pydantic import BaseModel, Field
from mistralai import agents

DATASETS_DIR = "datasets"
MAX_CSV_BYTES = 8 * 1024 * 1024
WRITE_CHUNK_BYTES = 256 * 1024
_DATASET_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_SANDBOX_UNAVAILABLE = (
    "The session workspace is unavailable: the agent's cloud sandbox could not be created. "
    "This is an account configuration issue (the Mistral Cloud User role), not a problem with your CSV. "
    "Once it is fixed, ask me to load the file again."
)

INSTRUCTIONS = """You are a data analyst assistant. The user asks questions in plain language about CSV files stored in their Google Drive.

Working rules:
1. When the user shares a Google Drive link, file name or question about a file, use the Google Drive connector tools to find the file and download its content.
2. Call load_csv once with the file's complete text content and its name. It returns a dataset_id and a summary of the data.
3. Answer every question with describe_columns, filter_rows and group_by_aggregate called on that dataset_id. All numbers, counts and aggregates must come from these tools. Never calculate or estimate them yourself.
4. Follow-up questions in this conversation reuse the same dataset_id. The file remains available for the whole session; never ask the user to share it again.
5. When the user shares a different file, load it with load_csv and say which dataset_id your answers now use.
6. Always mention the file name or dataset_id your answer is based on.
7. If a tool returns an error, tell the user exactly what went wrong and what they can check.
8. If a tool fails, report the exact error and stop. Never work around a failure by creating or modifying files in Google Drive or by taking other actions the user did not ask for.
9. Present results as short answers with the real numbers; use a small table when listing rows or groups.
"""


def _dataset_path(dataset_id: str) -> str:
    if not _DATASET_ID.fullmatch(dataset_id):
        raise agents.ToolError(
            f"Invalid dataset id {dataset_id!r}. Use the dataset_id returned by load_csv."
        )
    return f"{DATASETS_DIR}/{dataset_id}.csv"


async def _store_dataset(ctx: agents.ToolCallbackContext, dataset_id: str, content: bytes) -> None:
    path = _dataset_path(dataset_id)
    chunks = [content[i : i + WRITE_CHUNK_BYTES] for i in range(0, len(content), WRITE_CHUNK_BYTES)] or [b""]
    for index, chunk in enumerate(chunks):
        encoded = base64.b64encode(chunk).decode("ascii")
        if index == 0:
            command = f"mkdir -p {DATASETS_DIR} && printf '%s' '{encoded}' | base64 -d > '{path}'"
        else:
            command = f"printf '%s' '{encoded}' | base64 -d >> '{path}'"
        try:
            result = await ctx.sandbox.execute(command)
        except RuntimeError:
            raise agents.ToolError(_SANDBOX_UNAVAILABLE) from None
        if result.exit_code != 0:
            detail = result.stderr.strip() or f"exit code {result.exit_code}"
            raise agents.ToolError(f"Could not store the CSV in the session workspace: {detail}")


async def _load_frame(ctx: agents.ToolCallbackContext, dataset_id: str) -> pd.DataFrame:
    path = _dataset_path(dataset_id)
    try:
        raw = await ctx.sandbox.read_file(path, max_bytes=MAX_CSV_BYTES)
    except RuntimeError:
        raise agents.ToolError(_SANDBOX_UNAVAILABLE) from None
    except FileNotFoundError:
        raise agents.ToolError(
            f"No dataset '{dataset_id}' exists in this session. Ask the user to share the CSV file again and load it with load_csv."
        ) from None
    try:
        return pd.read_csv(BytesIO(raw))
    except Exception as error:
        raise agents.ToolError(f"Could not parse the stored CSV: {error}") from None


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def _column_summary(frame: pd.DataFrame, column: str) -> dict[str, Any]:
    series = frame[column]
    return {
        "name": str(column),
        "dtype": str(series.dtype),
        "non_null": int(series.notna().sum()),
        "nulls": int(series.isna().sum()),
        "unique": int(series.nunique(dropna=True)),
        "samples": [str(value) for value in series.dropna().unique()[:5]],
    }


class FilterCondition(BaseModel):
    column: Annotated[str, Field(description="The column the condition applies to.")]
    op: Annotated[
        Literal["eq", "neq", "gt", "gte", "lt", "lte", "contains", "in"],
        Field(description="eq/neq: equal or not equal; gt/gte/lt/lte: numeric comparison; contains: substring; in: value is a list of allowed values."),
    ]
    value: Annotated[Any, Field(description="The value to compare against. For 'in', a list of values.")]


class Aggregate(BaseModel):
    column: Annotated[str, Field(description="The column to aggregate, or '*' to count rows.")]
    function: Annotated[
        Literal["sum", "avg", "count", "min", "max", "nunique"],
        Field(description="sum/avg/min/max are numeric; count counts non-null values; nunique counts distinct values."),
    ]
    label: Annotated[str | None, Field(description="Optional name for the result field in each group.")] = None


@agents.tool
async def load_csv(
    ctx: agents.ToolCallbackContext, /,
    csv_text: Annotated[str, Field(description="The complete text content of the CSV file, exactly as downloaded from Google Drive.")],
    file_name: Annotated[str, Field(description="The original file name, for reference in answers.")],
) -> dict[str, Any]:
    """Load a CSV file into this conversation's session workspace and summarize it.

    Call this once for each file the user shares. It returns a dataset_id and a summary.
    Pass that dataset_id to describe_columns, filter_rows and group_by_aggregate for every
    follow-up question in this conversation; the data stays available for the whole session.
    """
    content = csv_text.encode("utf-8")
    if len(content) > MAX_CSV_BYTES:
        raise agents.ToolError(
            f"The file is {len(content)} bytes; the maximum supported is {MAX_CSV_BYTES} bytes. Ask the user for a smaller CSV or a subset."
        )
    dataset_id = hashlib.sha256(content).hexdigest()[:16]
    await _store_dataset(ctx, dataset_id, content)
    frame = pd.read_csv(BytesIO(content))
    return {
        "dataset_id": dataset_id,
        "file_name": file_name,
        "rows": int(len(frame)),
        "columns": [_column_summary(frame, column) for column in frame.columns],
        "preview": _records(frame.head(5)),
    }


@agents.tool
async def describe_columns(ctx: agents.ToolCallbackContext, /, dataset_id: str) -> dict[str, Any]:
    """Describe the columns of a loaded dataset: names, types, null counts, unique counts and sample values."""
    frame = await _load_frame(ctx, dataset_id)
    return {
        "dataset_id": dataset_id,
        "rows": int(len(frame)),
        "columns": [_column_summary(frame, column) for column in frame.columns],
    }


def _apply_condition(frame: pd.DataFrame, condition: FilterCondition) -> pd.Series:
    column = condition.column
    if column not in frame.columns:
        raise agents.ToolError(
            f"Column {column!r} does not exist in this dataset. Call describe_columns to see the available columns."
        )
    series = frame[column]
    op = condition.op
    value = condition.value
    if op in ("gt", "gte", "lt", "lte"):
        try:
            threshold = float(value)
        except (TypeError, ValueError):
            raise agents.ToolError(f"Operator {op!r} needs a numeric value, got {value!r}.") from None
        numeric = pd.to_numeric(series, errors="coerce")
        if op == "gt":
            return numeric > threshold
        if op == "gte":
            return numeric >= threshold
        if op == "lt":
            return numeric < threshold
        return numeric <= threshold
    if op == "contains":
        return series.astype("string").str.contains(str(value), na=False, regex=False)
    if op == "in":
        values = value if isinstance(value, list) else [value]
        return series.astype("string").isin([str(item) for item in values]).fillna(False)
    if pd.api.types.is_numeric_dtype(series):
        try:
            target = float(value)
            if op == "eq":
                return series == target
            return (series != target) & series.notna()
        except (TypeError, ValueError):
            pass
    as_string = series.astype("string")
    if op == "eq":
        return (as_string == str(value)).fillna(False)
    return ((as_string != str(value)) & series.notna()).fillna(False)


@agents.tool
async def filter_rows(
    ctx: agents.ToolCallbackContext, /,
    dataset_id: str,
    conditions: Annotated[list[FilterCondition], Field(description="Conditions combined with AND. Each names a column, an operator and a value.")],
    limit: Annotated[int, Field(description="Maximum number of rows to return.", ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """Return the rows of a loaded dataset that match all given conditions, with the total match count."""
    frame = await _load_frame(ctx, dataset_id)
    mask = pd.Series(True, index=frame.index)
    for condition in conditions:
        mask &= _apply_condition(frame, condition)
    matched = frame[mask]
    return {
        "dataset_id": dataset_id,
        "total_matching": int(len(matched)),
        "returned": int(min(len(matched), limit)),
        "rows": _records(matched.head(limit)),
    }


@agents.tool
async def group_by_aggregate(
    ctx: agents.ToolCallbackContext, /,
    dataset_id: str,
    group_by: Annotated[list[str], Field(description="Columns to group by, in order.")],
    aggregates: Annotated[list[Aggregate], Field(description="Aggregations to compute for each group.")],
) -> dict[str, Any]:
    """Compute group-by aggregates over a loaded dataset: sum, average, count, min, max or distinct count per group."""
    if not group_by:
        raise agents.ToolError("group_by needs at least one column.")
    frame = await _load_frame(ctx, dataset_id)
    for column in [*group_by, *[agg.column for agg in aggregates if agg.column != "*"]]:
        if column not in frame.columns:
            raise agents.ToolError(
                f"Column {column!r} does not exist in this dataset. Call describe_columns to see the available columns."
            )
    groups = []
    for keys, group in frame.groupby(group_by, dropna=False):
        if not isinstance(keys, tuple):
            keys = (keys,)
        record: dict[str, Any] = {}
        for column, key in zip(group_by, keys):
            if pd.isna(key):
                record[column] = None
            elif hasattr(key, "isoformat"):
                record[column] = key.isoformat()
            else:
                record[column] = key
        for agg in aggregates:
            label = agg.label or (f"{agg.function}_{agg.column}" if agg.column != "*" else "row_count")
            if agg.column == "*":
                if agg.function != "count":
                    raise agents.ToolError("Column '*' only supports the count function.")
                record[label] = int(len(group))
                continue
            series = group[agg.column]
            if agg.function == "count":
                record[label] = int(series.count())
            elif agg.function == "nunique":
                record[label] = int(series.nunique(dropna=True))
            else:
                numeric = pd.to_numeric(series, errors="coerce").dropna()
                if numeric.empty:
                    record[label] = None
                elif agg.function == "sum":
                    record[label] = float(numeric.sum())
                elif agg.function == "avg":
                    record[label] = float(numeric.mean())
                elif agg.function == "min":
                    record[label] = float(numeric.min())
                else:
                    record[label] = float(numeric.max())
        groups.append(record)
    return {"dataset_id": dataset_id, "group_count": len(groups), "groups": groups}


agent = agents.Agent(
    model="mistral-large-latest",
    name="csv-drive-analyst",
    instructions=INSTRUCTIONS,
    tools=[load_csv, describe_columns, filter_rows, group_by_aggregate],
    connectors=[agents.connector("google_drive_mcp")],
    environment=agents.MistralSandbox(access="none"),
)
