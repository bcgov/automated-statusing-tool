import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import ast_api.database as database
import ast_api.main as api_main
from shared.models.models import JobStatus

pytestmark = pytest.mark.unit


class FakeRedis:
    def __init__(self):
        self._items = []

    def rpush(self, key, value):
        self._items.append(value)

    def lrange(self, key, start, end):
        stop = None if end == -1 else end + 1
        return self._items[start:stop]


class FakeQueue:
    def __init__(self):
        self.enqueued = []

    def enqueue(self, function, *args, **kwargs):
        self.enqueued.append((function, args, kwargs))


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "jobs.db"
    monkeypatch.setattr(database, "create_connection", lambda: sqlite3.connect(db_path))
    monkeypatch.setattr(api_main, "redis_client", FakeRedis())
    database.create_table()
    return db_path


@pytest.fixture
def fake_queue(monkeypatch):
    queue = FakeQueue()
    monkeypatch.setattr(api_main, "valkey_queue", queue)
    return queue


@pytest.fixture
def client(temp_db):
    with TestClient(api_main.app) as test_client:
        yield test_client


@pytest.fixture
def sample_job_payload():
    return {
        "name": "Alice",
        "email": "alice@example.com",
        "region": "Cariboo",
        "source": "1",
        "crown_file_number": "CF-1001",
        "disposition_number": "DISP-2002",
        "parcel_number": "PARCEL-3003",
        "generate_maps": True,
        "export_overlap_results": False,
    }


def test_create_job_in_queue_and_db(client, sample_job_payload):
    response = client.post("/api/jobs", data=sample_job_payload)

    assert response.status_code == 201
    body = response.json()
    assert body["job"]["name"] == "Alice"
    assert body["item"]["region"] == "Cariboo"
    assert body["item"]["source"] == "1"
    assert body["item"]["status"] == JobStatus.QUEUED.value

    queue_items = [json.loads(item) for item in api_main.redis_client.lrange("jobs_queue", 0, -1)]
    assert len(queue_items) == 1
    assert queue_items[0]["name"] == "Alice"
    assert queue_items[0]["job_id"] == body["item"]["job_id"]
    assert database.get_jobs() == [(
        1,
        "Alice",
        "alice@example.com",
        "Cariboo",
        "1",
        "CF-1001",
        "DISP-2002",
        "PARCEL-3003",
        1,
        0,
        JobStatus.QUEUED.value,
    )]


def test_jobs_table_does_not_include_area_of_interest(temp_db):
    with sqlite3.connect(temp_db) as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(jobs)")
        }

    assert "area_of_interest" not in columns


def test_create_table_adds_source_to_existing_jobs_table(temp_db):
    with sqlite3.connect(temp_db) as connection:
        connection.execute("ALTER TABLE jobs DROP COLUMN source")

    database.create_table()

    with sqlite3.connect(temp_db) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(jobs)")
        }

    assert "source" in columns


@pytest.mark.parametrize(
    "missing_identifier",
    ["crown_file_number", "disposition_number", "parcel_number"],
)
def test_tantalis_source_requires_all_identifiers(
    client,
    sample_job_payload,
    missing_identifier,
):
    payload = {**sample_job_payload, missing_identifier: ""}

    response = client.post("/api/jobs", data=payload)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "TANTALIS source requires file, disposition, and parcel identifiers"
    )
    assert database.get_jobs() == []
    assert api_main.redis_client.lrange("jobs_queue", 0, -1) == []


def test_invalid_source_is_rejected_without_creating_job(
    client,
    sample_job_payload,
):
    payload = {**sample_job_payload, "source": "3"}

    response = client.post("/api/jobs", data=payload)

    assert response.status_code == 422
    assert database.get_jobs() == []
    assert api_main.redis_client.lrange("jobs_queue", 0, -1) == []


def test_get_job_by_id_returns_queue_item(client, sample_job_payload):
    create_response = client.post("/api/jobs", data=sample_job_payload)
    job_id = create_response.json()["item"]["job_id"]

    response = client.get(f"/api/jobs/{job_id}")

    assert response.status_code == 200
    assert response.json()["job_id"] == job_id
    assert response.json()["name"] == "Alice"


def test_get_job_by_id_returns_404_for_missing_job(client):
    response = client.get("/api/jobs/missing-job-id")

    assert response.status_code == 404
    assert response.json()["detail"] == "Job not found"


def test_upload_source_reads_multipart_file(client):
    response = client.post(
        "/api/jobs",
        data={
            "name": "Alice",
            "email": "alice@example.com",
            "region": "Cariboo",
            "source": "2",
            "generate_maps": "false",
            "export_overlap_results": "true",
        },
        files={"upload_file": ("aoi.geojson", b'{"type":"FeatureCollection","features":[]}', "application/geo+json")},
    )

    assert response.status_code == 201
    assert response.json()["upload"] == {
        "filename": "aoi.geojson",
        "size_bytes": len(b'{"type":"FeatureCollection","features":[]}'),
    }
    assert database.get_jobs()[0][4] == "2"


def test_upload_source_persists_aoi(client, temp_db, fake_queue):
    upload_content = json.dumps(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"label": "test area"},
                    "geometry": {
                        "type": "Point",
                        "coordinates": [-123.1, 49.2],
                    },
                }
            ],
        }
    ).encode()

    response = client.post(
        "/api/jobs",
        data={
            "name": "Alice",
            "email": "alice@example.com",
            "region": "Cariboo",
            "source": "2",
        },
        files={
            "upload_file": (
                "aoi.geojson",
                upload_content,
                "application/geo+json",
            )
        },
    )

    assert response.status_code == 201
    with sqlite3.connect(temp_db) as connection:
        stored_body = connection.execute(
            "SELECT body FROM jobs"
        ).fetchone()[0]

    stored_job = json.loads(stored_body)
    assert response.json()["job"]["source"] == 2
    assert stored_job["source"] == 2
    feature = stored_job["aoi"]["features"][0]
    assert feature["properties"]["label"] == "test area"
    assert feature["geometry"]["type"] == "Point"
    assert feature["geometry"]["coordinates"] == [-123.1, 49.2]
    assert len(fake_queue.enqueued) == 1


def test_tantalis_source_is_stored_as_integer(
    client,
    temp_db,
    sample_job_payload,
):
    response = client.post("/api/jobs", data=sample_job_payload)

    assert response.status_code == 201
    assert response.json()["job"]["source"] == 1

    with sqlite3.connect(temp_db) as connection:
        stored_body = connection.execute(
            "SELECT body FROM jobs"
        ).fetchone()[0]

    assert json.loads(stored_body)["source"] == 1


def test_invalid_spatial_upload_does_not_create_or_enqueue_job(
    client,
    temp_db,
    fake_queue,
):
    response = client.post(
        "/api/jobs",
        data={
            "name": "Alice",
            "email": "alice@example.com",
            "region": "Cariboo",
            "source": "2",
        },
        files={"upload_file": ("invalid.geojson", b"not spatial data")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Uploaded file could not be read as a spatial dataset"
    )
    with sqlite3.connect(temp_db) as connection:
        job_count = connection.execute(
            "SELECT COUNT(*) FROM jobs"
        ).fetchone()[0]
    assert job_count == 0
    assert fake_queue.enqueued == []


def test_upload_source_requires_file(client):
    response = client.post(
        "/api/jobs",
        data={
            "name": "Alice",
            "email": "alice@example.com",
            "region": "Cariboo",
            "source": "2",
        },
    )

    assert response.status_code == 422


def test_get_jobs_returns_empty_list_when_table_has_no_jobs(temp_db):
    assert database.get_jobs() == []


def test_create_job_without_aoi_options_stores_and_queues_the_defaults(client, sample_job_payload, temp_db):
    response = client.post("/api/jobs", data=sample_job_payload)

    defaults = {"dissolve_mode": "full_union", "dissolve_fields": [], "allow_overlaps": False, "part_policy": "multi_part"}
    assert response.status_code == 201
    assert response.json()["item"]["aoi_options"] == defaults
    with sqlite3.connect(temp_db) as connection:
        stored = connection.execute("SELECT aoi_options FROM jobs").fetchone()[0]
    assert json.loads(stored) == defaults


def test_aoi_options_form_fields_reach_the_queue(client, sample_job_payload):
    payload = {
        **sample_job_payload,
        "dissolve_mode": "by_fields",
        "dissolve_fields": ["BLOCK", "ZONE"],
        "allow_overlaps": "true",
    }

    response = client.post("/api/jobs", data=payload)

    assert response.status_code == 201
    queued = json.loads(api_main.redis_client.lrange("jobs_queue", 0, -1)[0])
    assert queued["aoi_options"] == {
        "dissolve_mode": "by_fields",
        "dissolve_fields": ["BLOCK", "ZONE"],
        "allow_overlaps": True,
        "part_policy": "multi_part",
    }


@pytest.mark.parametrize(
    "aoi_fields, reason",
    [
        ({"dissolve_mode": "by_fields"}, "needs at least one dissolve field"),
        ({"dissolve_fields": ["BLOCK"]}, "only be used with dissolve_mode 'by_fields'"),
        ({"dissolve_mode": "by_district"}, "Input should be"),
        ({"part_policy": "exploded"}, "not available yet"),
    ],
)
def test_bad_aoi_options_are_rejected_without_creating_job(client, sample_job_payload, aoi_fields, reason):
    response = client.post("/api/jobs", data={**sample_job_payload, **aoi_fields})

    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert database.get_jobs() == []
    assert api_main.redis_client.lrange("jobs_queue", 0, -1) == []


def test_create_table_adds_aoi_options_to_existing_jobs_table(temp_db):
    with sqlite3.connect(temp_db) as connection:
        connection.execute("ALTER TABLE jobs DROP COLUMN aoi_options")

    database.create_table()

    with sqlite3.connect(temp_db) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(jobs)")}

    assert "aoi_options" in columns
