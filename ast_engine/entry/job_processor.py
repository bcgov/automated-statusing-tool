import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
import sqlite3 
from ast_api.config.settings import Settings
import redis

import geopandas as gpd

from ast_engine.config.registry import utils
from ast_engine.entry.worker import AstJob, JobStatus, run_worker

settings = Settings()
redis_client = redis.Redis(
    host=settings.redis_host,
    port=settings.redis_port,
    db=settings.redis_database,
    password=settings.redis_password.get_secret_value() if settings.redis_password else None,
    decode_responses=True,
)


def cache_job_state(job_id: str, status: str, result: dict | None = None, error: str | None = None) -> None:
    state = {"status": status}
    if result is not None:
        state["result"] = result
    if error is not None:
        state["error"] = error
    redis_client.set(f"ast:job:{job_id}:state", json.dumps(state), ex=86400)



def process_job(queue_item: str):
    # Temporary: use one registry configured for all jobs.
    # Hard coded right now -> ! 
    registry = utils.load_yaml(Path(str(settings.registry)))
    cache_job_state(str(queue_item), "Processing")

    with sqlite3.connect("ast_api/jobs.db") as conn:
        call = conn.execute(
            "SELECT body FROM jobs WHERE job_id = ?", (str(queue_item),)
        ).fetchone()

        print(call)
        
        body = json.loads(call[0]) 
        raw_source = body["source"]
        if isinstance(raw_source, bool) or raw_source not in (1, 2, "1", "2"):
            raise ValueError(f"Unsupported job source: {raw_source!r}")
        source = int(raw_source)

        if source == 1: 
            # source is Tantalis
            pass 

        if source == 2: 
            # source is File Upload
            aoi_geojson = body["aoi"]
            # The sample jobs contain a GeoJSON Feature; the engine expects
            # a FeatureCollection with a "features" list. 
            if aoi_geojson.get("type") == "Feature":
                aoi_geojson = {
                    "type": "FeatureCollection",
                    "features": [aoi_geojson],
                }

            aoi_gdf = gpd.GeoDataFrame.from_features(aoi_geojson["features"])
            aoi_gdf = aoi_gdf.set_crs("EPSG:4326", allow_override=True)

            engine_job = AstJob(
                job_id=body["job_id"],
                registries=[("demo", registry)],
                created_at=datetime.now(UTC).isoformat(),
                user=body["name"],
                aoi_id= "aoi" + body["job_id"],
                aoi_name="aoi" + body["job_id"],
                aoi=json.loads(aoi_gdf.to_json()),
                status=JobStatus.QUEUED,
            )

            completed_job = run_worker(engine_job, publish=False)
            if completed_job is None:
                raise RuntimeError(f"Engine failed for AOI {body['job_id']}")
            if completed_job.status == JobStatus.COMPLETED:
                cache_job_state(
                    str(queue_item),
                    "Completed",
                    result=completed_job.result,
                )
            else:
                cache_job_state(
                    str(queue_item),
                    "Failed",
                    error=completed_job.error,
                )

