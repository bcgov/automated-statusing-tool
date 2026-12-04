# Delivering job results to the frontend

This guide explains what happens after you click **Submit**, where the result
travels, and how it appears in the results dialog. Redis is the short-lived
handoff between the worker and API; React state holds the received result in the
browser's memory while the page is open.

## In brief

1. The frontend submits the job to `POST /api/jobs`.
2. The API returns a `job_id` and queues a worker task with that same ID.
3. The worker runs the analysis and stores its result in Redis under that ID.
4. The frontend polls `GET /api/results/{job_id}`.
5. On completion, React stores the result in `jobResults`.
6. `ResultsWindow` renders the job and its results.

In the current UI, **Submit** runs this live flow. **Load Test Data** loads a
local sample JSON file instead; it does not submit a job.

## Why use Redis?

The API, RQ worker, and browser run in separate processes. The worker cannot
directly update React state, and its Python memory is not shared with the API
process. Redis is the shared handoff: the worker writes the job state and result,
and the API reads them when the browser polls.

The data path is:

```text
Browser                         API                         RQ worker
   |                             |                               |
   | POST /api/jobs              |                               |
   |---------------------------->| create application job ID     |
   |                             | enqueue process_job(job_id)   |
   |                             |------------------------------>|
   |                             |                               | run_worker()
   |                             |                               | serialize AstResults
   |                             |                               | write Redis state
   | GET /api/results/{job_id}   |                               |
   |---------------------------->| read Redis state              |
   |<----------------------------| return result when complete   |
   | setJobResults(result)       |                               |
   | ResultsWindow renders       |                               |
```

## Job ID

The API creates an application job UUID and uses it for the persisted job and
worker argument. The enqueue call also supplies it as RQ's task ID:

```python
queue.enqueue(
    "ast_engine.entry.job_processor.process_job",
    queue_item.job_id,
    job_id=queue_item.job_id,
)
```

The positional `queue_item.job_id` is passed to `process_job`; the `job_id=...`
keyword sets the RQ task's own ID. They intentionally match, so the same UUID is
used in the browser's result URL and Redis key.

The engine result also has an `aoi_id`. It identifies the area of interest and
is not used for result lookup.

## Worker: produce and cache the result

`run_worker()` runs the analysis and places the JSON-compatible result on the
returned `AstJob`:

```python
job.result = ast_results.model_dump(mode="json")
```

Using JSON mode converts values such as UUIDs and datetimes into serializable
values. No result file is required for this handoff.

`job_processor.process_job()` writes a state object to this Redis key:

```text
ast:job:<job_id>:state
```

While running, the value has the status `Processing`. On a normal completion,
the worker writes `Completed` and includes the result; if `run_worker()` returns
a failed job, it writes `Failed` and includes the error:

```json
{
  "status": "Completed",
  "result": {
    "job_id": "...",
    "aoi_id": "...",
    "execution_time": 12.34,
    "results": []
  }
}
```

The Redis value expires after 24 hours. The API and worker must connect to the
same Redis instance and database for this handoff to work.

### Redis connection configuration

Check this before debugging a missing result. In the current code, the API's
Redis client is created with `localhost:6379`, while `job_processor` builds its
client from `Settings` (host, port, database, and optional password). They must
resolve to the same Redis/Valkey server and database. In containers,
`localhost` means the current container, not another service container; configure
the API and worker to use the Redis service address and matching credentials.

## API: serve the cached state

`GET /api/results/{job_id}` reads the Redis key and returns a response shaped
like:

```json
{
  "job_id": "the-application-job-uuid",
  "status": "Completed",
  "result": {
    "job_id": "the-application-job-uuid",
    "aoi_id": "the-aoi-id",
    "execution_time": 12.34,
    "results": []
  },
  "error": null
}
```

If no Redis entry exists yet, the endpoint responds with `404`. The existing
`GET /api/results` route serves sample data and is separate from this per-job
result route.

## Frontend: poll and hold the result in memory

In `ast-form.tsx`, the form already owns React state for results:

```tsx
const [jobResults, setJobResults] = useState<JobPayload[]>([]);
```

After submitting to `POST /api/jobs`, the frontend reads the returned job ID and
polls `/api/results/{job_id}` once per second, for up to two minutes:

- `404`: no result state yet; keep polling.
- `Processing`: keep polling.
- `Completed`: call `setJobResults([result])`.
- `Failed`: show the returned error.
- Other HTTP errors or a two-minute timeout: show a submission error.

`jobResults` is in-memory React state. It survives rerenders but is lost on page
reload or navigation that unmounts the component. Redis is the server-side,
short-lived handoff. SQLite stores the submitted job body and its initial
`Queued` status. **The worker currently does not update the SQLite status** as
the job progresses; the result endpoint reads status from Redis.

`ResultsWindow` receives the state as a prop:

```tsx
<ResultsWindow jobResults={jobResults} />
```

When the state is populated, the results list appears. Selecting a job opens
the dialog and renders its datasets, AOI parts, analysis values, and features.
The frontend's `JobPayload` interfaces describe the expected result shape.

## Running and troubleshooting

For the full flow, start the API, Redis/Valkey, the RQ worker that processes
`ast_engine.entry.job_processor.process_job`, and the Vite frontend. The Vite
development server proxies `/api` requests to the backend. The worker must be
able to read the submitted job from the same SQLite database used by the API,
and both API and worker must share the Redis instance described above.

The current `job_processor` implementation runs uploaded AOIs (`source == 2`).
The Tantalis branch (`source == 1`) is not implemented there yet.

The page does not currently show a progress indicator while polling. It updates
the results display only after it receives a completed result. If you see no
result after two minutes, use the job ID from the `POST /api/jobs` response in
the `curl` check below and inspect the worker/API logs.

To check a particular run, substitute its application/RQ job ID:

```bash
curl http://localhost:8000/api/results/<job_id>
```

- A `404` means the state key is not available in Redis yet (or the ID/Redis
  instance is wrong). The frontend treats `404` as "not ready" and continues
  polling until its two-minute timeout.
- `Processing` means the worker has started but has not written its final state.
- `Completed` should include a non-null `result`.
- `Failed` includes an error if `run_worker()` returned a failed job.

Unexpected exceptions in `job_processor` may prevent a final `Failed` state
from being written; in that case, the key may remain `Processing` or may not
exist, so inspect the RQ worker logs. The cached state is temporary, not a
durable archive of results. React memory is even shorter-lived: reloads clear
it, and Redis expiry or restart can remove the server-side copy.
