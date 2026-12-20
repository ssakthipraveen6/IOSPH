"""Tests for .csv report parsing, donut chart type, and external config/excel-charts.yaml."""
from __future__ import annotations

from pathlib import Path

from sentinel.exceldash.reader import convert_workbook, load_external_charts
from sentinel.exceldash.shape import SortChoice, build_chart_from_cache


def test_csv_convert_and_external_donut_chart(tmp_path: Path):
    csv_path = tmp_path / "jenkins.csv"
    csv_path.write_text(
        "Status,Count\n"
        "online,18\n"
        "offline,2\n",
        encoding="utf-8",
    )
    cache_dir = tmp_path / "cache" / "jenkins"
    meta = convert_workbook(csv_path, cache_dir)
    assert "data" in meta.sheets
    assert meta.sheets["data"].row_count == 2
    assert "Count" in meta.sheets["data"].numeric

    charts_yaml = tmp_path / "excel-charts.yaml"
    charts_yaml.write_text(
        "jenkins:\n"
        "  - chart: status-donut\n"
        "    sheet: data\n"
        "    type: donut\n"
        "    title: Agents by status\n"
        "    x: Status\n"
        "    y: [Count]\n",
        encoding="utf-8",
    )
    specs = load_external_charts("jenkins", set(meta.sheets), config_path=charts_yaml)
    assert len(specs) == 1
    assert specs[0].type == "donut"
    assert specs[0].chart == "status-donut"

    built = build_chart_from_cache(
        specs[0],
        meta.sheets["data"],
        cache_dir,
        [],
        SortChoice(),
        env="staging",
        app_env="staging",
        built_at=meta.built_at,
    )
    assert built["type"] == "donut"
    assert built["labels"] == ["online", "offline"]
    assert built["series"][0]["values"] == [18.0, 2.0]
