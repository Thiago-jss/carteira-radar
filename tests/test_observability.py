from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from test_api import RUN, record, snapshot

from carteira_radar.api import create_app


def metrics(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    return {
        (sample.name, frozenset(sample.labels.items())): sample.value
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    }


def sample(values, metric, **labels):
    return values.get((metric, frozenset(labels.items())), 0)


def test_scrapes_do_not_trigger_snapshot_load_and_failure_is_diagnostic(tmp_path, caplog):
    root = tmp_path / "private-marker"
    client = TestClient(create_app(root))
    cold = metrics(client)
    assert sample(cold, "radar_snapshot_load_duration_seconds_count") == 0
    assert client.get("/health/ready").status_code == 503
    after = metrics(client)
    assert sample(after, "radar_snapshot_loads_total", outcome="failure") == 1
    assert sample(after, "radar_snapshot_load_duration_seconds_count") == 1
    assert sample(after, "radar_api_requests_total", route="/health/ready", status_class="5xx") == 1
    assert "reason=missing" in caplog.text and "private-marker" not in caplog.text
    snapshot(root, [record("A", "2025-05", 0.5)])
    assert client.get("/health/ready").json() == {"status": "ready", "run_id": RUN}
    assert sample(metrics(client), "radar_snapshot_loads_total", outcome="success") == 1


def test_concurrent_first_load_is_counted_once_and_keeps_snapshot_pinned(tmp_path):
    snapshot(tmp_path, [record("A", "2025-05", 0.0), record("B", "2025-05", None)])
    app = create_app(tmp_path)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: TestClient(app).get("/health/ready").json(), range(8)))
    assert all(result["run_id"] == RUN for result in results)
    (tmp_path / "CURRENT").write_text("b" * 32)
    client = TestClient(app)
    assert client.get("/health/ready").json()["run_id"] == RUN
    values = metrics(client)
    assert sample(values, "radar_snapshot_loads_total", outcome="success") == 1
    assert sample(values, "radar_snapshot_load_duration_seconds_count") == 1
    assert sample(values, "radar_snapshot_rows", status="scored", cohort="heldout") == 1
    assert sample(values, "radar_snapshot_rows", status="unscored", cohort="heldout") == 1


def test_entity_request_uses_route_template_without_raw_identifier(tmp_path):
    snapshot(tmp_path, [record("private-entity-marker", "2025-05", 0.5)])
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/v1/entities/private-entity-marker?private-query").status_code == 200
    response = client.get("/metrics")
    assert "private-entity-marker" not in response.text and "private-query" not in response.text
    values = metrics(client)
    assert (
        sample(
            values,
            "radar_api_requests_total",
            route="/api/v1/entities/{entity_id:path}",
            status_class="2xx",
        )
        == 1
    )
    assert sample(values, "radar_api_request_duration_seconds_count", route="/metrics") == 0
