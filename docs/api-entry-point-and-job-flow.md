# AST API Entry Point and Job Flow

## Overview

`ast_api/main.py` is the FastAPI entry point for receiving, storing, and queueing AST jobs. It provides endpoints for creating jobs, listing jobs, retrieving individual jobs, inspecting the queue, and returning sample results.

The API uses:

- **FastAPI** for HTTP routes
- **SQLite** for persistent job records
- **Redis/RQ** for queueing background work
- **GeoPandas** for reading uploaded spatial datasets
- **Pydantic** for request and data-model validation
- **AST Engine** for processing uploaded AOI jobs

## Infrastructure

At module startup:

- Application settings are loaded using `Settings`.
- A Redis client connects to `localhost:6379`.
- An RQ queue named `ast_job_queue` is created.
- The FastAPI application is initialized.
- Starting the application creates the SQLite jobs table if it does not already exist.

The SQLite database is located at:

```text
ast_api/jobs.db
```

Table and database operations are implemented in `ast_api/database.py`.

## Job Data Models

The shared models are defined in `shared_models/models.py`.

### JobStatus

Supported status values are:

- `Queued`
- `Processing`
- `Publishing`
- `Completed`
- `Failed`

### CreateJob

A `CreateJob` contains:

- Unique job ID
- Name and email
- Region
- Source type
- Tantalis identifiers, when applicable
- Map generation option
- Overlap result export option
- AOI processing options
- Job status
- Area-of-interest data

### JobQueueItem

The queue item model is currently limited to:

- `job_id`

### AOIOptions

Uploaded and spatial jobs support these AOI processing options:

- `dissolve_mode`
  - `full_union`
  - `by_fields`
  - `preserve_features`
- `dissolve_fields`
- `allow_overlaps`
- `part_policy`
  - `multi_part`
  - `exploded`

The `exploded` policy is not currently available.

## Job Creation

The main job creation endpoint is:

```text
POST /api/jobs
```

It accepts multipart form data containing requester information, region, source type, Tantalis identifiers or an uploaded spatial file, and optional processing options.

A unique UUID is generated for each submitted job.

### Source 1: Tantalis

For Tantalis jobs, the API requires:

- Crown file number
- Disposition number
- Parcel number

Missing any of these identifiers produces a `422 Unprocessable Content` response.

When all identifiers are present, the API creates a `CreateJob` containing them and stores the job in SQLite.

### Source 2: Uploaded Spatial File

For uploaded AOI jobs:

1. The API requires an uploaded file.
2. GeoPandas reads the uploaded spatial dataset.
3. Datetime fields are converted to ISO-formatted strings.
4. The dataset is converted to GeoJSON.
5. The GeoJSON is stored as the job's `aoi`.
6. The job is stored in SQLite.

If the file cannot be read as a spatial dataset, the API returns a `422 Unprocessable Content` response.

Uploaded AOI options are validated using `AOIOptions`, but the options are not currently assigned to the `CreateJob` instance.

## Queueing and Processing

After the job is persisted:

```python
queue.enqueue(
    "ast_api.job_management.test.process_job",
    queue_item.job_id,
)
```

RQ therefore calls `process_job()` and passes only the job ID.

The worker:

1. Loads the registry configuration.
2. Loads the job body from SQLite using the job ID.
3. Reads the source type.
4. Processes uploaded spatial AOIs by converting their GeoJSON into a GeoDataFrame.
5. Builds an `AstJob`.
6. Executes `run_worker()` against the AST engine.

The engine result is returned from `run_worker()`. If processing does not return a completed job, the worker raises an engine failure.

## SQLite Storage

`ast_api/database.py` manages the SQLite jobs database.

On startup, the API creates a `jobs` table when needed. The table contains:

- `job_id`
- `body`
- `status`

The `body` column stores the complete JSON representation of the `CreateJob`. This allows the worker to retrieve the original job details after receiving only the job ID.

## API Endpoints

### Create a Job

```text
POST /api/jobs
```

Creates and stores a job, then enqueues it for processing.

### List SQLite Jobs

```text
GET /jobs
```

Returns basic job records stored in SQLite.

### List Queued Jobs

```text
GET /api/jobs
```

Reads items from the Redis list named `jobs_queue`.

### Retrieve a Job

```text
GET /api/jobs/{job_id}
```

Searches the Redis `jobs_queue` list for a matching job ID.

Returns `404 Job not found` when no matching item exists.

### Debug the Queue

```text
GET /api/debug/queue
```

Returns:

- Queue item count
- Queue item contents

### Retrieve Results

```text
GET /api/results
```

Returns a sample JSON result from:

```text
ast_api/tests/data/results.json
```

This is currently a sample endpoint rather than a dynamic result lookup.

## Current Implementation Gaps and Risks

The following items should be considered known implementation limitations:

1. `upload_metadata` is initialized but never populated.
2. AOI dissolve options are validated but not copied into `CreateJob`.
3. Redis queue names are inconsistent:
   - RQ uses `ast_job_queue`.
   - API lookup endpoints read `jobs_queue`.
4. Redis connection settings are partly hardcoded:
   - Redis is connected directly to `localhost:6379`.
   - Docker configuration and settings may use different host and password values.
5. Tantalis worker handling is incomplete.
6. The worker compares a string source value against integer `1`, even though the API source model uses `"1"` and `"2"`.
7. The worker calls `json.loads()` on `body["aoi"]`, although the serialized job body contains an object for uploaded GeoJSON.
8. The queue item model contains only `job_id`, while several tests and potential API consumers expect additional job fields.
9. There is a mismatch between persistent SQLite storage and Redis queue lookup.
10. The file upload and job-processing flow needs an end-to-end integration test with a real RQ worker.

## Architectural Summary

```text
Client
  |
  | Multipart HTTP request
  v
FastAPI /api/jobs
  |
  |-- Validate request and spatial data
  |-- Generate UUID
  |-- Save complete job to SQLite
  |-- Create RQ queue item
  |
  v
Redis / RQ
  |
  v
process_job(job_id)
  |
  |-- Load job from SQLite
  |-- Load registry configuration
  |-- Convert uploaded AOI to GeoDataFrame
  |-- Build AstJob
  |
  v
AST Engine
  |
  v
Processing result or failure
```
