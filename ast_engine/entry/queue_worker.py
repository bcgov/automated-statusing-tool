# ast_engine/entry/queue_worker.py

import os
import sys
import json
import signal
import logging
from rq import Worker, Queue, Connection
from redis import Redis


from ast_engine.config.logging_config import setup_logging
from ast_engine.config.settings import Settings
from ast_engine.storage import read_aoi_from_storage
from shared_modules.models import JobStatus
from shared_modules.models.engine import AstEngineJob
from shared_modules.database import SessionLocal, get_job, update_job_status
from ast_engine.entry.worker import run_worker

settings = Settings()
setup_logging()
# Configure logging
logger = logging.getLogger(__name__)

class AstEngineWorker(Worker):
    """
    Subclass of RQ Worker that handles graceful shutdowns. 
    When OpenShift sends SIGTERM, it stops accepting *new* jobs 
    and finishes the currently active job before exiting.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.handle_signals = True
        self._shutdown_requested = False

        # Trap termination signals from OpenShift/Kubernetes
        signal.signal(signal.SIGTERM, self.request_shutdown)
        signal.signal(signal.SIGINT, self.request_shutdown)

    def request_shutdown(self, signum, frame):
        logger.info(f"Received signal {signum}. Shutting down gracefully after current job finishes...")
        self._shutdown_requested = True
        # Tell RQ to stop fetching new jobs from the queue
        self.set_state('stopped')

def process_queue_job(job_data: dict):
    """
    RQ entry point wrapper that unpacks dictionary data into an AstJob 
    and executes the analysis pipeline.
    """
    job_id = job_data.get("job_id")
    publish = job_data.pop("publish", False)
    logger.info("RQ Worker picked up job-id: %s", job_id)
    # Open a DB session to retrieve the job record
    db = SessionLocal()
    try:
        db_job = get_job(db, job_id)
        if not db_job:
            logger.error(f"Job {job_id} not found in database.")
            return JobStatus.FAILED

        # Update status in DB to PROCESSING
        update_job_status(db, job_id, JobStatus.PROCESSING)

        # Saturate AstEngineJob from the database JSON payload
        job_dict = json.loads(db_job.payload)
        job = AstEngineJob(**job_dict)

        # Load AOI from storage using the stored aoi_path URI
        if job.aoi_path and not job.aoi:
            job.aoi = read_aoi_from_storage(job.aoi_path)

        # Execute your existing worker logic
        completed_job = run_worker(job, publish=publish)
        
        # Update final status in DB
        update_job_status(db, job_id, completed_job.status)
        return completed_job.status

    except Exception as e:
        logger.exception(f"Error processing job {job_id}: {e}")
        update_job_status(db, job_id, JobStatus.FAILED, error=str(e))
        return JobStatus.FAILED
    finally:
        db.close()
def main():
    
    queue_name = settings.job_queue

    logger.info(f"Connecting to Valkary/Redis at {settings.redis_host}:{settings.redis_port}/{str(settings.redis_database)}...")
    redis_client = Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_database,
    )

    # Verify connection
    try:
        redis_client.ping()
        logger.info("Successfully connected to Valkey/Redis.")
    except Exception as e:
        logger.error(f"Failed to connect to Valkey/Redis: {e}")
        sys.exit(1)

    with Connection(redis_client):
        # Listen to the designated queue using our custom AstEngineWorker class
        queues = [Queue(queue_name)]
        worker = AstEngineWorker(queues)
        
        logger.info(f"Starting worker listening on queue: {queue_name}")
        worker.work(burst=False)

if __name__ == "__main__":
    main()