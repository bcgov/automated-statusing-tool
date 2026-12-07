import logging
from uuid import UUID

from shared.database.jobs import get_job, update_job_status
from shared.models.models import JobStatus
from ast_engine.entry.worker import AstJob, JobStatus as EngineJobStatus

from pathlib import Path
from ast_engine.config.registry.utils import load_yaml

from ast_engine.entry.worker import run_worker

logger = logging.getLogger(__name__)

REGISTRY_PATH = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "registry"
    / "tab1"
    / "tab1.yaml"
)

def build_ast_job(job, registries):
    """Convert an API CreateJob into an execution-ready AstJob."""

    if job.source == 1:
        raise NotImplementedError(
            "TANTALIS AOI resolution has not been implemented yet."
        )

    if not job.aoi or "features" not in job.aoi:
        raise ValueError(
            f"Job {job.job_id} does not contain a valid GeoJSON FeatureCollection."
        )

    return AstJob(
        job_id=UUID(job.job_id),
        registries=registries,
        created_at=job.created_at.isoformat(),
        user=job.email,
        aoi_id=job.aoi_id,
        aoi_name=job.name,
        aoi=job.aoi,
        aoi_options=job.aoi_options,
        status=EngineJobStatus.PROCESSING,
    )

def process_job(job_id):
    logger.info("Processing AST job: %s", job_id)

    job = get_job(str(UUID(job_id)))

    if job is None:
        raise ValueError(f"Job not found: {job_id}")

    logger.info("Successfully retrieved AST job: %s", job_id)

    try:
        # Record that the job has started.
        update_job_status(job_id, JobStatus.PROCESSING)

        registries = [("tab1", load_yaml(REGISTRY_PATH))]

        ast_job = build_ast_job(job, registries)

        result = run_worker(ast_job)

        if result.status == EngineJobStatus.FAILED:
            raise RuntimeError(result.error or "AST processing failed.")

        # Record successful completion.
        update_job_status(job_id, JobStatus.COMPLETED)

        logger.info("Successfully completed AST job: %s", job_id)

        return result

    except Exception as exc:
        logger.exception("AST job failed: %s", job_id)

        # Persist the failure before allowing RQ to mark the job as failed.
        update_job_status(
            job_id,
            JobStatus.FAILED,
            error=str(exc),
        )

        raise