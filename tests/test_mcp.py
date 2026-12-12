import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest
from test_api import RUN, record, snapshot

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_local_stdio_lists_and_returns_only_aggregate_evidence(tmp_path):
    directory = snapshot(tmp_path, [record("private-marker", "2025-05", None)])
    report = {
        "protocol": "frozen-temporal-v2",
        "status": "ok",
        "selected": "xgboost",
        "splits": {
            "test": {"start": "2025-05", "end": "2025-05", "rows": 10, "labeled_complete_rows": 9}
        },
        "models": {"xgboost": {"test": {"n": 9, "positives": 1, "average_precision": 0.42}}},
        "tracking": {"path": "/private/tracker"},
    }
    raw = json.dumps(report).encode()
    (directory / "benchmark.json").write_bytes(raw)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(kind="synthetic", point_in_time=False)
    manifest["sha256"]["benchmark.json"] = hashlib.sha256(raw).hexdigest()
    manifest_path.write_text(json.dumps(manifest))

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "carteira_radar.mcp_server"],
            cwd=Path(__file__).resolve().parents[1],
            env={"RADAR_ARTIFACTS": str(tmp_path)},
        )
        async with (
            asyncio.timeout(15),
            stdio_client(params) as (read, write),
            ClientSession(read, write) as session,
        ):
            initialization = await session.initialize()
            assert initialization.serverInfo.name == "radar-wallet"
            listing = await session.list_tools()
            assert {tool.name for tool in listing.tools} == {
                "get_benchmark_summary",
                "get_snapshot_coverage",
            }
            summary = await session.call_tool("get_benchmark_summary")
            assert not summary.isError
            value = summary.structuredContent
            assert value["run_id"] == RUN and value["kind"] == "synthetic"
            assert value["models"]["xgboost"]["average_precision"] == 0.42
            assert "/private/tracker" not in str(value)
            coverage = await session.call_tool("get_snapshot_coverage", {"month": "2025-05"})
            assert not coverage.isError
            counts = coverage.structuredContent
            assert (counts["total"], counts["scored"], counts["unscored"]) == (1, 0, 1)
            assert counts["coverage"] == 0 and "private-marker" not in str(counts)
            assert counts["by_cohort"]["heldout"]["total"] == 1
            for query, error in (
                ({"month": "2025-13"}, "invalid_input:"),
                ({"month": "2025-04"}, "month_not_found:"),
                ({"month": "2025-05", "entity_id": "private-marker"}, "invalid_input:"),
            ):
                response = await session.call_tool("get_snapshot_coverage", query)
                assert response.isError and response.content[0].text.startswith(error)
                assert "private-marker" not in response.content[0].text

    asyncio.run(exercise())


def test_bad_checksum_is_sanitized_and_does_not_become_zero_coverage(tmp_path):
    from carteira_radar.api import Snapshot
    from carteira_radar.mcp_server import CoverageQuery, query_snapshot

    root = tmp_path / "private-path-marker"
    directory = snapshot(root, [record("private-entity-marker", "2025-05", 0.5)])
    with (directory / "predictions.json").open("a") as handle:
        handle.write(" ")
    response = query_snapshot(
        Snapshot(root), "get_snapshot_coverage", CoverageQuery(month="2025-05")
    )
    assert response.isError
    assert response.content[0].text.startswith("snapshot_unavailable:")
    assert "private-" not in response.content[0].text
