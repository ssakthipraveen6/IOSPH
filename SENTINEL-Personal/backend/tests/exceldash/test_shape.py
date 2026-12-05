from datetime import datetime, timezone

from sentinel.exceldash.reader import ChartSpec, Sheet
from sentinel.exceldash.shape import SortChoice, build_chart


def _jobs_sheet() -> Sheet:
    return Sheet(
        name="Jobs",
        headers=["job", "passed", "failed"],
        rows=[
            {"job": "a", "passed": 100, "failed": 2},
            {"job": "b", "passed": 50, "failed": 12},
            {"job": "c", "passed": 80, "failed": 9},
        ],
        numeric={"passed", "failed"},
        dates=set(),
    )


def test_user_sort_beats_spec_sort():
    sheet = _jobs_sheet()
    spec = ChartSpec("top", "Top", "Jobs", "bar", "job", ["failed"], "passed", "desc", None, "")
    out = build_chart(spec, sheet, SortChoice(by="failed", dir="desc", top_n=2), env=None, app_env="prod")
    assert out["labels"] == ["b", "c"]
    assert out["sorted_by"] == "failed"


def test_spec_sort_then_sheet_order():
    sheet = _jobs_sheet()
    spec_sorted = ChartSpec("s1", "S1", "Jobs", "bar", "job", ["failed"], "failed", "desc", None, "")
    out1 = build_chart(spec_sorted, sheet, SortChoice(), env=None, app_env="prod")
    assert out1["labels"] == ["b", "c", "a"]
    assert out1["sorted_by"] == "failed"

    spec_plain = ChartSpec("s2", "S2", "Jobs", "bar", "job", ["failed"], None, "desc", None, "")
    out2 = build_chart(spec_plain, sheet, SortChoice(), env=None, app_env="prod")
    assert out2["labels"] == ["a", "b", "c"]
    assert out2["sorted_by"] is None


def test_blanks_last_text_after_numbers_both_directions():
    sheet = Sheet(
        name="Mix",
        headers=["k", "v"],
        rows=[
            {"k": "five", "v": 5},
            {"k": "blank", "v": None},
            {"k": "text", "v": "n/a"},
            {"k": "nine", "v": 9},
        ],
        numeric=set(),
        dates=set(),
    )
    spec = ChartSpec("m", "Mix", "Mix", "bar", "k", ["v"], None, "desc", None, "")
    desc = build_chart(spec, sheet, SortChoice(by="v", dir="desc"), env=None, app_env="prod")
    assert desc["labels"] == ["nine", "five", "text", "blank"]

    asc = build_chart(spec, sheet, SortChoice(by="v", dir="asc"), env=None, app_env="prod")
    assert asc["labels"] == ["five", "nine", "text", "blank"]


def test_unknown_sort_column_is_ignored_with_warning():
    sheet = _jobs_sheet()
    spec = ChartSpec("s", "S", "Jobs", "bar", "job", ["failed"], "failed", "desc", None, "")
    out = build_chart(spec, sheet, SortChoice(by="nope"), env=None, app_env="prod")
    assert out["labels"] == ["b", "c", "a"]
    assert out["warnings"] == ["unknown sort column 'nope'"]


def test_top_n_clamped():
    rows = [{"job": f"j{i}", "failed": i} for i in range(600)]
    sheet = Sheet("Jobs", ["job", "failed"], rows, {"failed"}, set())
    spec = ChartSpec("s", "S", "Jobs", "bar", "job", ["failed"], "failed", "desc", None, "")
    out = build_chart(spec, sheet, SortChoice(top_n=10_000), env=None, app_env="prod")
    assert out["rows_total"] == 600
    assert out["rows_shown"] == 500
    assert len(out["labels"]) == 500


def test_line_with_date_x_drawn_in_time_order():
    sheet = Sheet(
        name="Builds",
        headers=["day", "failed"],
        rows=[
            {"day": datetime(2026, 12, 1, tzinfo=timezone.utc), "failed": 10},
            {"day": datetime(2026, 12, 2, tzinfo=timezone.utc), "failed": 1},
            {"day": datetime(2026, 12, 3, tzinfo=timezone.utc), "failed": 30},
            {"day": datetime(2026, 12, 4, tzinfo=timezone.utc), "failed": 20},
        ],
        numeric={"failed"},
        dates={"day"},
    )
    spec = ChartSpec("b", "Builds", "Builds", None, "day", ["failed"], None, "desc", None, "")
    out = build_chart(spec, sheet, SortChoice(by="failed", dir="desc", top_n=3), env=None, app_env="prod")
    assert out["type"] == "line"
    assert out["labels"] == [
        "2026-12-01T00:00:00Z",
        "2026-12-03T00:00:00Z",
        "2026-12-04T00:00:00Z",
    ]


def test_env_rows():
    sheet = Sheet(
        name="Builds",
        headers=["job", "env", "failed"],
        rows=[
            {"job": "p", "env": "prod", "failed": 1},
            {"job": "s", "env": "staging", "failed": 2},
            {"job": "a", "env": "all", "failed": 3},
            {"job": "b", "env": None, "failed": 4},
        ],
        numeric={"failed"},
        dates=set(),
    )
    spec = ChartSpec("b", "Builds", "Builds", "bar", "job", ["failed"], None, "desc", None, "")
    stg = build_chart(spec, sheet, SortChoice(), env="staging", app_env="prod")
    assert stg["labels"] == ["s", "a"]
    prd = build_chart(spec, sheet, SortChoice(), env="prod", app_env="prod")
    assert prd["labels"] == ["p", "a", "b"]


def test_non_numeric_y_is_none_not_zero():
    sheet = Sheet(
        name="Mix",
        headers=["k", "v"],
        rows=[{"k": "ok", "v": 7}, {"k": "bad", "v": "n/a"}],
        numeric=set(),
        dates=set(),
    )
    spec = ChartSpec("m", "Mix", "Mix", "bar", "k", ["v"], None, "desc", None, "")
    out = build_chart(spec, sheet, SortChoice(), env=None, app_env="prod")
    assert out["series"][0]["values"] == [7, None]


def test_type_defaults():
    date_sheet = Sheet(
        "D",
        ["day", "v1", "v2"],
        [{"day": datetime(2026, 12, 1, tzinfo=timezone.utc), "v1": 1, "v2": 2}],
        {"v1", "v2"},
        {"day"},
    )
    out_line = build_chart(ChartSpec("d", "D", "D", None, None, [], None, "desc", None, ""), date_sheet, SortChoice(), None, "prod")
    assert out_line["type"] == "line"

    text_sheet = Sheet("T", ["k", "v1", "v2"], [{"k": "x", "v1": 5, "v2": 9}], {"v1", "v2"}, set())
    out_bar = build_chart(ChartSpec("t", "T", "T", None, None, [], None, "desc", None, ""), text_sheet, SortChoice(), None, "prod")
    assert out_bar["type"] == "bar"

    out_pie = build_chart(ChartSpec("p", "P", "T", "pie", "k", ["v1", "v2"], None, "desc", None, ""), text_sheet, SortChoice(), None, "prod")
    assert len(out_pie["series"]) == 1

    out_stat = build_chart(ChartSpec("s", "S", "T", "stat", "k", ["v1", "v2"], None, "desc", None, ""), text_sheet, SortChoice(), None, "prod")
    assert [s["values"] for s in out_stat["series"]] == [[5], [9]]
