"""Process-local serving metrics; no experiment data, payloads or external export."""

import logging
from collections import Counter as Counts

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

logger = logging.getLogger(__name__)

API_ROUTES = frozenset(
    {
        "/health/ready",
        "/api/v1/benchmark",
        "/api/v1/predictions",
        "/api/v1/entities/{entity_id:path}",
    }
)


class ServingMetrics:
    def __init__(self):
        self.registry = CollectorRegistry()
        self.loads = Counter(
            "radar_snapshot_loads",
            "Snapshot load attempts by outcome.",
            ["outcome"],
            registry=self.registry,
        )
        self.load_duration = Histogram(
            "radar_snapshot_load_duration_seconds",
            "Time spent loading the snapshot.",
            registry=self.registry,
        )
        self.requests = Counter(
            "radar_api_requests",
            "API responses by route template and status class.",
            ["route", "status_class"],
            registry=self.registry,
        )
        self.request_duration = Histogram(
            "radar_api_request_duration_seconds",
            "API request handling duration before body transfer.",
            ["route"],
            registry=self.registry,
        )
        self.rows = Gauge(
            "radar_snapshot_rows",
            "Published entity-month rows in the process snapshot.",
            ["status", "cohort"],
            registry=self.registry,
        )
        for outcome in ("success", "failure"):
            self.loads.labels(outcome)

    def request_completed(self, route, status: int, duration: float) -> None:
        if route in API_ROUTES:
            self.requests.labels(route, f"{status // 100}xx").inc()
            self.request_duration.labels(route).observe(duration)

    def load_failed(self, duration: float, reason: str) -> None:
        self.loads.labels("failure").inc()
        self.load_duration.observe(duration)
        logger.warning("snapshot_load_failed reason=%s duration_seconds=%.6f", reason, duration)

    def load_succeeded(self, duration: float, run_id: str, counts: Counts) -> None:
        self.loads.labels("success").inc()
        self.load_duration.observe(duration)
        for status in ("scored", "unscored"):
            for cohort in ("heldout", "latest_in_snapshot"):
                self.rows.labels(status, cohort).set(counts[status, cohort])
        logger.info(
            "snapshot_loaded run_id=%s duration_seconds=%.6f rows=%d unscored=%d",
            run_id,
            duration,
            sum(counts.values()),
            sum(value for (status, _), value in counts.items() if status == "unscored"),
        )
