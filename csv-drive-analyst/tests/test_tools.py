import asyncio

import pytest
from mistralai import agents

import main as analyst

SAMPLE = """name,region,sales,date
Alice,North,10,2026-01-05
Bob,South,20,2026-01-06
Carol,North,30,2026-01-07
Dan,,40,2026-01-08
"""


@pytest.fixture(autouse=True)
def clean_store():
    analyst._DATASETS.clear()
    yield
    analyst._DATASETS.clear()


def load(text=SAMPLE, name="sales.csv"):
    return asyncio.run(analyst.load_csv(text, name))


def test_load_csv_summarizes():
    result = load()
    assert result["file_name"] == "sales.csv"
    assert result["rows"] == 4
    assert result["dataset_id"] in analyst._DATASETS
    columns = {column["name"]: column for column in result["columns"]}
    assert columns["sales"]["non_null"] == 4
    assert columns["region"]["nulls"] == 1
    assert len(result["preview"]) == 4


def test_load_csv_is_content_addressed():
    first = load()
    second = load()
    assert first["dataset_id"] == second["dataset_id"]
    assert len(analyst._DATASETS) == 1


def test_load_csv_rejects_oversize(monkeypatch):
    monkeypatch.setattr(analyst, "MAX_CSV_BYTES", 10)
    with pytest.raises(agents.ToolError, match="maximum supported"):
        load(text="a,b\n1,2\n3,4\n", name="big.csv")


def test_describe_columns():
    dataset_id = load()["dataset_id"]
    result = asyncio.run(analyst.describe_columns(dataset_id))
    columns = {column["name"]: column for column in result["columns"]}
    assert result["rows"] == 4
    assert columns["sales"]["dtype"].startswith("int")
    assert columns["region"]["unique"] == 2
    assert set(columns["region"]["samples"]) == {"North", "South"}


def test_filter_rows_numeric_comparison():
    dataset_id = load()["dataset_id"]
    result = asyncio.run(
        analyst.filter_rows(
            dataset_id,
            [analyst.FilterCondition(column="sales", op="gt", value=15)],
        )
    )
    assert result["total_matching"] == 3
    assert {row["name"] for row in result["rows"]} == {"Bob", "Carol", "Dan"}


def test_filter_rows_multiple_conditions():
    dataset_id = load()["dataset_id"]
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


def test_filter_rows_contains_and_in():
    dataset_id = load()["dataset_id"]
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


def test_filter_rows_unknown_column():
    dataset_id = load()["dataset_id"]
    with pytest.raises(agents.ToolError, match="does not exist"):
        asyncio.run(
            analyst.filter_rows(
                dataset_id, [analyst.FilterCondition(column="missing", op="eq", value=1)]
            )
        )


def test_missing_dataset_asks_for_reload():
    with pytest.raises(agents.ToolError, match="not loaded"):
        asyncio.run(analyst.describe_columns("doesnotexist123"))


def test_group_by_sum():
    dataset_id = load()["dataset_id"]
    result = asyncio.run(
        analyst.group_by_aggregate(
            dataset_id,
            ["region"],
            [analyst.Aggregate(column="sales", function="sum")],
        )
    )
    totals = {group["region"]: group["sum_sales"] for group in result["groups"]}
    assert totals == {"North": 40.0, "South": 20.0, None: 40.0}


def test_group_by_count_and_avg():
    dataset_id = load()["dataset_id"]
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


def test_group_by_unknown_column():
    dataset_id = load()["dataset_id"]
    with pytest.raises(agents.ToolError, match="does not exist"):
        asyncio.run(
            analyst.group_by_aggregate(
                dataset_id, ["region"], [analyst.Aggregate(column="missing", function="sum")]
            )
        )
