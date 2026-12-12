"""Read-only MCP adapter for aggregate benchmark and coverage queries."""

import asyncio
import os
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .api import MONTH, RUN_ID, Snapshot

Month = Annotated[str, Field(pattern=MONTH, min_length=7, max_length=7)]
Kind = Literal["synthetic", "cvm_revised_history"]
Cohort = Literal["heldout", "latest_in_snapshot"]
COHORTS: tuple[Cohort, ...] = ("heldout", "latest_in_snapshot")
Split = Literal["train", "validation", "test"]
Model = Literal["momentum", "logistic", "xgboost"]
Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0, strict=True)]


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(Closed):
    pass


class CoverageQuery(Closed):
    month: Month


class Provenance(Closed):
    run_id: str = Field(pattern=RUN_ID)
    kind: Kind
    point_in_time: Literal[False]


class Window(Closed):
    start: Month | None
    end: Month | None
    rows: Count
    labeled_complete_rows: Count


class TestMetrics(Closed):
    n: Count
    positives: Count
    average_precision: Fraction | None = None
    brier: Fraction | None = None
    precision_at_10pct: Fraction | None = None
    recall_at_10pct: Fraction | None = None


class BenchmarkSummary(Provenance):
    protocol: Literal["frozen-temporal-v2"]
    status: Literal["ok", "insufficient_data"]
    selected: Literal["logistic", "xgboost"] | None
    splits: dict[Split, Window]
    models: dict[Model, TestMetrics]


class Counts(Closed):
    total: Count
    scored: Count
    unscored: Count
    coverage: Fraction


class Coverage(Provenance, Counts):
    month: Month
    by_cohort: dict[Cohort, Counts]


def counts(rows) -> Counts:
    statuses = Counter(row.status for row in rows)
    scored, unscored = statuses["scored"], statuses["unscored"]
    total = scored + unscored
    return Counts(total=total, scored=scored, unscored=unscored, coverage=scored / total)


def project(row, fields):
    return {field: row[field] for field in fields if field in row}


def summary(report, provenance: Provenance) -> BenchmarkSummary:
    result = BenchmarkSummary(
        **provenance.model_dump(),
        protocol=report["protocol"],
        status=report["status"],
        selected=report.get("selected"),
        splits={
            name: project(report["splits"][name], Window.model_fields)
            for name in ("train", "validation", "test")
            if name in report["splits"]
        },
        models={
            name: project(report["models"][name]["test"], TestMetrics.model_fields)
            for name in ("momentum", "logistic", "xgboost")
            if name in report["models"]
        },
    )
    if result.status == "ok" and result.selected not in result.models:
        raise ValueError("Selected model is missing from the report")
    return result


def fail(code, message):
    return CallToolResult(
        isError=True, content=[TextContent(type="text", text=f"{code}: {message}")]
    )


def query_snapshot(source: Snapshot, name: str, args: Empty | CoverageQuery):
    try:
        report, manifest, by_month, _ = source.contents
        provenance = Provenance.model_validate(project(manifest, Provenance.model_fields))
        if name == "get_benchmark_summary":
            return summary(report, provenance).model_dump()
        if not isinstance(args, CoverageQuery) or args.month not in by_month:
            return fail("month_not_found", "Competência não disponível neste snapshot.")
        rows = by_month[args.month]
        by_cohort = {
            key: counts(group)
            for key in COHORTS
            if (group := [row for row in rows if row.cohort == key])
        }
        return Coverage(
            **provenance.model_dump(),
            **counts(rows).model_dump(),
            month=args.month,
            by_cohort=by_cohort,
        ).model_dump()
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return fail("snapshot_unavailable", "Snapshot indisponível ou inválido.")


def build_server(source: Snapshot) -> Server:
    server = Server("portfolio-radar")
    active: asyncio.Task | None = None
    tools = {
        "get_benchmark_summary": (
            "Resume o benchmark retrospectivo ativo.",
            Empty,
            BenchmarkSummary,
        ),
        "get_snapshot_coverage": (
            "Conta as linhas com e sem escore de uma competência.",
            CoverageQuery,
            Coverage,
        ),
    }

    @server.list_tools()
    async def list_tools():
        return [
            Tool(
                name=name,
                description=description,
                inputSchema=inputs.model_json_schema(),
                outputSchema=output.model_json_schema(),
                annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
            )
            for name, (description, inputs, output) in tools.items()
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict):
        nonlocal active
        if name not in tools:
            return fail("unknown_tool", "Ferramenta indisponível.")
        try:
            args = tools[name][1].model_validate(arguments)
        except ValidationError:
            return fail("invalid_input", "Parâmetros inválidos; use o contrato da ferramenta.")
        if active is not None and not active.done():
            return fail("busy", "Já existe uma consulta em andamento.")
        active = asyncio.create_task(asyncio.to_thread(query_snapshot, source, name, args))
        try:
            return await asyncio.wait_for(asyncio.shield(active), timeout=20)
        except TimeoutError:
            return fail("timeout", "A consulta excedeu o tempo disponível.")

    return server


async def main() -> None:
    server = build_server(Snapshot(Path(os.getenv("RADAR_ARTIFACTS", "artifacts"))))
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
