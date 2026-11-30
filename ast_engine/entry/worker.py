import os
import logging
from pathlib import Path
import geopandas as gpd
from datetime import datetime, UTC
from uuid import UUID
from enum import StrEnum
from typing import Optional, Any, Iterable
from pydantic import BaseModel, Field

from shared_models.models import AOIOptions
from ast_engine.core.aoi import AOIBuilder, AOIBuildRequest, AOIRequest
from ast_engine.core.aoi.exceptions import AOIError, AOIValidationError
from ast_engine.config.registry.models import DataAdapter
from ast_engine.core.execution import run_analysis, build_tasks
from ast_engine.core.results import AstResults
from ast_engine.core.data_adapters.oracle import OracleConnection
from ast_engine.utils.diagnostics import DiagnosticTracker
from ast_engine.storage.publisher import ResultsPublisher
from ast_engine.storage import create_results_writer, JobStorageContext
from ast_engine.storage.models import OperatorArtifact
from ast_engine.config.settings import Settings
from ast_engine.config.registry.models import DataAdapter

logger = logging.getLogger(__name__)
settings = Settings()

class JobStatus(StrEnum):
    QUEUED = "Queued"
    PROCESSING = "Processing"
    PUBLISHING = "Publishing"
    COMPLETED = "Completed"
    FAILED = "Failed"

#Payload structure TODO: ensure aoi crs is same as api and frontend
class AstJob(BaseModel):
    job_id: UUID
    registries: Iterable[tuple[str, Any]]
    created_at: Optional[str] = None
    user: str
    aoi_id: str
    aoi_name: str
    aoi: dict[str, Any] #gdf.to_json()
    aoi_options: AOIOptions = Field(default_factory=AOIOptions)
    status: Optional [JobStatus]
    
# def publish_results(job: AstJob, ast_results: AstResults):
#     # Publishes AstResults to local disk storage or S3

#     logging.debug("Publish [job-id: %s]: Started",job.job_id)
#     job.status = JobStatus.PUBLISHING

#     # hey -- AstResults is a Pydantic model, so we can serialize it to JSON directly
#     output_dir = Path(settings.temp_dir) / str(job.job_id)
#     output_dir.mkdir(parents=True, exist_ok=True)
#     raw_results_file = output_dir / "raw_results.json"
#     raw_results_file.write_text(ast_results.model_dump_json())

#     # catalog the operator artifacts
#     operator_outputs = []
#     for dataset_group in ast_results.results:
#         for part in dataset_group.parts:
#             result = part.result
#             if result.spatial_link:
#                 operator_output = OperatorArtifact(registry=result.registry,operator=result.operator_type.value,dataset_name=dataset_group.dataset_name,path=result.spatial_link,part_id=part.aoi_part_id)
#                 operator_outputs.append(operator_output)
    
#     completed_at = datetime.now(UTC).isoformat()

#     # Publisher will upload all items in the manifest paths
#     storage_context = JobStorageContext(job_id=job.job_id,created_date=job.created_at)
#     writer = create_results_writer(context=storage_context)
#     publisher = ResultsPublisher(writer=writer)
#     artifacts = publisher.publish_job_results(
#         job_id=job.job_id,
#         user=job.user,
#         created_at=job.created_at,
#         completed_at=completed_at,
#         execution_time=ast_results.execution_time,
#         status="success",
#         engine_version="1.0.0", # TODO: draw from config
#         raw_results_json=raw_results_file,
#         operator_outputs=operator_outputs
#         # Include other optional paths as they become available:
#         # extracted_gpkg=..., 
#         # aoi_geojson=...,
#     )
#     logging.debug("Publish [job-id: %s]: Completed", job.job_id)
#     return {"job":job, "artifacts": artifacts}

def run_worker(job: AstJob, publish: bool = False):
    # executes ast_engine and optionally publishes using storage settings in ast_engine.config.settings
    # returns job with updated status: COMPLETED, or FAILED with the reason in job.error
    logger.info("Worker Processing [job-id:%s]", job.aoi_id)
    if publish is True:
        logger.info("Worker Processing [job-id:%s] -- Publication On: %s storage", job.aoi_id,settings.storage_type)
    else:
        logger.info("Worker Processing [job-id:%s] -- Publication OFF", job.aoi_id)
        
    job.status = JobStatus.PROCESSING
    conn = None
    conn = None
    
    try:
        # Form the AOI
        gdf = gpd.GeoDataFrame.from_features(job.aoi["features"])
        

        logging.info("Setting AOI area of interest to EPSG:4326")
        gdf.crs ="EPSG:4326"
        logger.debug("AOI GeoDataFrame has crs %s", str(gdf.crs))
        
        # How the user chose to report a multi-row AOI (#219). part_policy is not passed yet:
        # AOIOptions refuses "exploded" until the AOI part builder supports it (#237).
        options = job.aoi_options
        request = AOIRequest(aoi_id=job.aoi_id, name=job.aoi_name, target_crs= settings.system_crs,
                             dissolve_mode=options.dissolve_mode,
                             dissolve_fields=tuple(options.dissolve_fields),
                             allow_overlaps=options.allow_overlaps)
        built = AOIBuilder().build_from_request(AOIBuildRequest(spec=request, raw_gdf=gdf))
        # Stop on AOI validation errors, as the old from_gdf did; log the warnings.
        for issue in built.warnings:
            logger.warning("AOI warning %s: %s", issue.code, issue.message)
        if built.has_errors:
            raise AOIValidationError("; ".join(f"{issue.code}: {issue.message}" for issue in built.errors))
        aoi = built.aoi

        tasks = build_tasks(job.registries)

        if any(task.source_type == DataAdapter.ORACLE for task in tasks):
            if (
                settings.oracle_user is None
                or settings.oracle_password is None
                or settings.oracle_host is None
                or settings.oracle_database is None
            ):
                raise RuntimeError("Oracle connection settings are incomplete")

            
            conn = OracleConnection(username=settings.oracle_user,
                                    password=settings.oracle_password.get_secret_value(),
                                    hostname=f'{settings.oracle_host}:{settings.oracle_port}/{settings.oracle_database}'
                                    )
        
        
        tracker = DiagnosticTracker()
        # engage engine
        ast_results = run_analysis(
            aoi=aoi,
            tasks=tasks,
            job_id=job.job_id,
            oracle_connection= conn,
            tracker=tracker,
            settings=None
        )

        output_path = Path("ast/results") / f"{job.job_id}.json"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(ast_results.model_dump_json(indent=2), encoding="utf-8")

        # option pubilsh results
        if publish is True:
            pass
            #publish_results(job=job, ast_results=ast_results)
        job.status = JobStatus.COMPLETED

    except AOIError as e:
        # The AOI cannot be used as submitted (e.g. a missing dissolve field, overlapping
        # parts, a sliver): fail the job and keep the reason for the user.
        logger.warning("Job %s failed, AOI rejected: %s", job.job_id, e)
        job.status = JobStatus.FAILED
        job.error = str(e)
        return job

    except Exception as e:
        logger.exception(f"Job with run_worker {job.job_id} failed catastrophically.")
        job.status = JobStatus.FAILED
        job.error = "The analysis could not be completed. The details are in the worker log."
    finally:
        if conn is not None:
            conn.close()

    return job

        # TODO: Handel errors in execution and publication

    finally: 
        if conn is not None: 
            conn.close()