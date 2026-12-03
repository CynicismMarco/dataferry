from __future__ import annotations

import json

from fastapi.testclient import TestClient

from dataferry.api.app import create_app
from dataferry.config import DataFerryConfig

HEADERS = {"X-API-Key": "test-key"}


def test_health_is_public(client: TestClient) -> None:
    response = client.get("/health?probe=true")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["sources"]["demo"] == "up"


def test_api_key_is_required(client: TestClient) -> None:
    assert client.get("/v1/sources").status_code == 401
    assert client.get("/v1/sources", headers={"X-API-Key": "wrong"}).status_code == 401


def test_lists_sources_tables_and_schema(client: TestClient) -> None:
    sources = client.get("/v1/sources", headers=HEADERS)
    assert sources.status_code == 200
    assert sources.json()[0]["name"] == "demo"
    assert sources.json()[0]["dialect"] == "sqlite"

    tables = client.get("/v1/sources/demo/tables", headers=HEADERS)
    assert tables.status_code == 200
    assert "customers" in tables.json()

    schema = client.get("/v1/sources/demo/tables/customers", headers=HEADERS)
    assert schema.status_code == 200
    assert schema.json()["columns"][0]["name"] == "id"


def test_queries_rows_with_filters_and_pagination(client: TestClient) -> None:
    response = client.get(
        "/v1/sources/demo/tables/customers/rows",
        headers=HEADERS,
        params=[
            ("filter", "city:eq:HK"),
            ("order", "id:desc"),
            ("limit", "1"),
            ("columns", "id,name"),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert len(body["items"]) == 1
    assert body["items"][0].keys() == {"id", "name"}


def test_invalid_filter_returns_400(client: TestClient) -> None:
    response = client.get(
        "/v1/sources/demo/tables/customers/rows",
        headers=HEADERS,
        params=[("filter", "bad-expression")],
    )

    assert response.status_code == 400


def test_insert_and_delete_rows(client: TestClient) -> None:
    inserted = client.post(
        "/v1/sources/demo/tables/customers/rows",
        headers=HEADERS,
        json={"rows": [{"id": 4, "name": "Dave", "city": "SG", "active": 1}]},
    )
    assert inserted.status_code == 201
    assert inserted.json()["affected"] == 1

    rows = client.get(
        "/v1/sources/demo/tables/customers/rows", headers=HEADERS
    ).json()
    assert rows["total"] == 4

    deleted = client.request(
        "DELETE",
        "/v1/sources/demo/tables/customers/rows",
        headers=HEADERS,
        json={"filters": {"id": 4}},
    )
    assert deleted.status_code == 200
    assert deleted.json()["affected"] == 1


def test_read_only_api_rejects_writes(config: DataFerryConfig) -> None:
    read_only = config.model_copy(deep=True)
    read_only.server.read_only = True
    with TestClient(create_app(read_only)) as client:
        response = client.post(
            "/v1/sources/demo/tables/customers/rows",
            headers=HEADERS,
            json={"rows": [{"id": 5, "name": "Eve"}]},
        )

    assert response.status_code == 403


def test_audit_file_records_requests(client: TestClient, config: DataFerryConfig) -> None:
    client.get("/v1/sources", headers=HEADERS)

    lines = config.audit.path.read_text(encoding="utf-8").strip().splitlines()
    events = [json.loads(line) for line in lines]
    assert any(event["event"] == "http_request" for event in events)
