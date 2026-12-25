import asyncio
from io import BytesIO

import pandas as pd
import pytest
from mistralai import agents

import main as analyst

SAMPLE = """name,region,sales,date
Alice,North,10,2026-01-05
Bob,South,20,2026-01-06
Carol,North,30,2026-01-07
Dan,,40,2026-01-08
"""


@pytest.fixture
def stored(monkeypatch):
    files = {}

    async def fake_store(ctx, dataset_id, content):
        analyst._dataset_path(dataset_id)
        files[dataset_id] = content

    async def fake_load(ctx, dataset_id):
        analyst._dataset_path(dataset_id)
        if dataset_id not in files:
            raise agents.ToolError(f"No dataset '{dataset_id}' exists in this session.")
        return pd.read_csv(BytesIO(files[dataset_id]))

    monkeypatch.setattr(analyst, "_store_dataset", fake_store)
    monkeypatch.setattr(analyst, "_load_frame", fake_load)
    return files


def load(stored, text=SAMPLE, name="sales.csv"):
    return asyncio.run(analyst.load_csv(text, name))


def test_load_csv_summarizes(stored):
    result = load(stored)
    assert result["file_name"] == "sales.csv"
    assert result["rows"] == 4
    assert result["dataset_id"] in stored
    columns = {column["name"]: column for column in result["columns"]}
    assert columns["sales"]["non_null"] == 4
    assert columns["region"]["nulls"] == 1
    assert len(result["preview"]) == 4


def test_load_csv_is_content_addressed(stored):
    first = load(stored)
    second = load(stored)
    assert first["dataset_id"] == second["dataset_id"]
    assert len(stored) == 1


def test_load_csv_rejects_oversize(stored, monkeypatch):
    monkeypatch.setattr(analyst, "MAX_CSV_BYTES", 10)
    with pytest.raises(agents.ToolError, match="maximum supported"):
        load(stored, text="a,b\n1,2\n3,4\n", name="big.csv")


def test_describe_columns(stored):
    dataset_id = load(stored)["dataset_id"]
    result = asyncio.run(analyst.describe_columns(dataset_id))
    columns = {column["name"]: column for column in result["columns"]}
    assert result["rows"] == 4
    assert columns["sales"]["dtype"].startswith("int")
    assert columns["region"]["unique"] == 2
    assert set(columns["region"]["samples"]) == {"North", "South"}


def test_filter_rows_numeric_comparison(stored):
    dataset_id = load(stored)["dataset_id"]
    result = asyncio.run(
        analyst.filter_rows(
            dataset_id,
            [analyst.FilterCondition(column="sales", op="gt", value=15)],
        )
    )
    assert result["total_matching"] == 3
    assert {row["name"] for row in result["rows"]} == {"Bob", "Carol", "Dan"}


def test_filter_rows_multiple_conditions(stored):
    dataset_id = load(stored)["dataset_id"]
    result = asyncio.run(
        analyst.filter_rows(
            dataset_id,
            [
                analyst.FilterCondition(column="region", op="eq", value="North"),
                analyst.FilterCondition(column="sales", op="gte", value=20),
            ],
        )
    )
    assert result["total_matching"] == 1
    assert result["rows"][0]["name"] == "Carol"


def test_filter_rows_contains_and_in(stored):
    dataset_id = load(stored)["dataset_id"]
    contains = asyncio.run(
        analyst.filter_rows(
            dataset_id, [analyst.FilterCondition(column="name", op="contains", value="li")]
        )
    )
    assert {row["name"] for row in contains["rows"]} == {"Alice"}
    included = asyncio.run(
        analyst.filter_rows(
            dataset_id, [analyst.FilterCondition(column="region", op="in", value=["North", "South"])]
        )
    )
    assert included["total_matching"] == 3


def test_filter_rows_unknown_column(stored):
    dataset_id = load(stored)["dataset_id"]
    with pytest.raises(agents.ToolError, match="does not exist"):
        asyncio.run(
            analyst.filter_rows(
                dataset_id, [analyst.FilterCondition(column="missing", op="eq", value=1)]
            )
        )


def test_filter_rows_missing_dataset(stored):
    with pytest.raises(agents.ToolError, match="No dataset"):
        asyncio.run(analyst.describe_columns("doesnotexist123"))


def test_group_by_sum(stored):
    dataset_id = load(stored)["dataset_id"]
    result = asyncio.run(
        analyst.group_by_aggregate(
            dataset_id,
            ["region"],
            [analyst.Aggregate(column="sales", function="sum")],
        )
    )
    totals = {group["region"]: group["sum_sales"] for group in result["groups"]}
    assert totals == {"North": 40.0, "South": 20.0, None: 40.0}


def test_group_by_count_and_avg(stored):
    dataset_id = load(stored)["dataset_id"]
    result = asyncio.run(
        analyst.group_by_aggregate(
            dataset_id,
            ["region"],
            [
                analyst.Aggregate(column="*", function="count", label="rows"),
                analyst.Aggregate(column="sales", function="avg", label="average_sales"),
            ],
        )
    )
    north = next(group for group in result["groups"] if group["region"] == "North")
    assert north["rows"] == 2
    assert north["average_sales"] == 20.0


def test_group_by_unknown_column(stored):
    dataset_id = load(stored)["dataset_id"]
    with pytest.raises(agents.ToolError, match="does not exist"):
        asyncio.run(
            analyst.group_by_aggregate(
                dataset_id, ["region"], [analyst.Aggregate(column="missing", function="sum")]
            )
        )


def test_dataset_path_rejects_unsafe_ids():
    with pytest.raises(agents.ToolError, match="Invalid dataset id"):
        analyst._dataset_path("../etc/passwd")
    with pytest.raises(agents.ToolError, match="Invalid dataset id"):
        analyst._dataset_path("has spaces")
    assert analyst._dataset_path("abc123_XYZ-9") == "datasets/abc123_XYZ-9.csv"


class _BrokenSandbox:
    async def execute(self, command):
        raise RuntimeError("The current session has no accessible executable sandbox")

    async def read_file(self, path, max_bytes=1024):
        raise RuntimeError("The current session has no accessible executable sandbox")


class _FakeCtx:
    sandbox = _BrokenSandbox()


def test_store_dataset_reports_sandbox_unavailable():
    with pytest.raises(agents.ToolError, match="cloud sandbox could not be created"):
        asyncio.run(analyst._store_dataset(_FakeCtx(), "abc123", b"a,b\n1,2\n"))


def test_load_frame_reports_sandbox_unavailable():
    with pytest.raises(agents.ToolError, match="cloud sandbox could not be created"):
        asyncio.run(analyst._load_frame(_FakeCtx(), "abc123"))
