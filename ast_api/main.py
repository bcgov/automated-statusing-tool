#main to run the fastapi backend connection to the ast_engine
import json
import logging
from pathlib import Path
import geopandas as gpd
import pandas as pd 
from uuid import UUID, uuid4

from shared.config.settings import RedisSettings
from shared.config.redis import create_redis_client
import rq

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from pydantic import ValidationError

from shared.database.jobs import create_job, create_table, get_job, get_jobs
from shared.models.models import AOIOptions, CreateJob, JobQueueItem, JobStatus


redis_settings = RedisSettings()
logger = logging.getLogger("ast_api.main")

redis_client = create_redis_client(redis_settings)

valkey_queue = rq.Queue(
    redis_settings.job_queue,
    connection=redis_client,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    create_table()
    yield


app = FastAPI(lifespan=lifespan)


@app.post("/api/jobs", status_code=status.HTTP_201_CREATED)
async def create_job_in_queue_and_db(
    name: str = Form(...),
    email: str = Form(...),
    region: str = Form(...),
    source: int = Form(..., ge=1, le=2),
    crown_file_number: str | None = Form(None),
    disposition_number: str | None = Form(None),
    parcel_number: str | None = Form(None),
    generate_maps: bool = Form(False),
    export_overlap_results: bool = Form(False),
    dissolve_mode: str = Form("full_union"),
    dissolve_fields: list[str] = Form([]),
    allow_overlaps: bool = Form(False),
    part_policy: str = Form("multi_part"),
    upload_file: UploadFile | None = File(None),
    queue: rq.Queue = Depends(lambda: valkey_queue),
):
    # Generate independent identifiers.
    job_id = str(uuid4())
    aoi_id = str(uuid4())

    # Validate and construct AOI processing options.
    try:
        aoi_options = AOIOptions(
            dissolve_mode=dissolve_mode,
            dissolve_fields=dissolve_fields,
            allow_overlaps=allow_overlaps,
            part_policy=part_policy,
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=e.errors(),
        )

    # TANTALIS source
    if source == 1:
        if not all((crown_file_number, disposition_number, parcel_number)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="TANTALIS source requires file, disposition, and parcel identifiers",
            )

        aoi = {
            "crown_file_number": crown_file_number,
            "disposition_number": disposition_number,
            "parcel_number": parcel_number,
        }

        job = CreateJob(
            job_id=job_id,
            aoi_id=aoi_id,
            name=name,
            email=email,
            region=region,
            source=source,
            crown_file_number=crown_file_number,
            disposition_number=disposition_number,
            parcel_number=parcel_number,
            generate_maps=generate_maps,
            export_overlap_results=export_overlap_results,
            aoi_options=aoi_options,
            status=JobStatus.QUEUED,
            aoi=aoi,
        )

    # Uploaded spatial file source
    elif source == 2:
        if upload_file is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Upload source requires an uploaded spatial file",
            )

        try:
            # Replace this section with your existing GeoPandas processing.
            gdf = gpd.read_file(upload_file.file)

            if gdf.crs is None:
                raise ValueError("Uploaded spatial data must have a defined CRS.")

            gdf = gdf.to_crs("EPSG:4326")

            # Convert datetime columns to JSON-compatible strings.
            for column in gdf.select_dtypes(include=["datetime", "datetimetz"]).columns:
                gdf[column] = gdf[column].astype(str)

            aoi_geojson = json.loads(gdf.to_json())

        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unable to process uploaded spatial file: {e}",
            )

        job = CreateJob(
            job_id=job_id,
            aoi_id=aoi_id,
            name=name,
            email=email,
            region=region,
            source=source,
            generate_maps=generate_maps,
            export_overlap_results=export_overlap_results,
            aoi_options=aoi_options,
            status=JobStatus.QUEUED,
            aoi=aoi_geojson,
        )

    # Persist before enqueueing.
    create_job(job)

    queue_item = JobQueueItem(job_id=job_id)

    queue.enqueue(
        "ast_engine.entry.job_handler.process_job",
        job_id,
        job_id=job_id,
    )

    return {
        "job": job.model_dump(mode="json"),
        "item": queue_item.model_dump(mode="json"),
    }


@app.get(
    "/api/jobs",
    status_code=status.HTTP_200_OK,
)
def read_jobs():
    return get_jobs()


@app.get("/api/jobs/{job_id}")
def read_job(job_id: str):
    job = get_job(job_id)

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found",
        )

    return job

@app.get("/api/debug/queue")
def debug_queue(queue: rq.Queue = Depends(lambda: valkey_queue)):
    return {
        "name": queue.name,
        "count": queue.count,
        "job_ids": queue.job_ids,
    }

@app.get("/api/jobs/{job_id}/results")
def get_job_results(job_id: str):
    try:
        validated_job_id = UUID(job_id)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid job ID",
        )

    results_path = Path("/data/results") / f"{validated_job_id}.json"

    if not results_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Results not found",
        )

    try:
        with results_path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=500,
            detail="Invalid results file",
        )