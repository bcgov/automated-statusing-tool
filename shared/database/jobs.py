import os
import json
from pathlib import Path
import sqlite3
from contextlib import closing

from shared.models.models import CreateJob, JobStatus

#create path anchored to the current file's directory
DB_PATH = Path(os.getenv("DB_PATH", "/data/jobs.db"))

def create_connection():
    return sqlite3.connect(DB_PATH)


def create_table():
    connection = create_connection()
    cursor = connection.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            job_id TEXT PRIMARY KEY,
            body TEXT NOT NULL, 
            status TEXT NOT NULL
                CHECK (status IN ('Queued', 'Processing', 'Publishing', 'Completed', 'Failed'))
        )
        """
    )
    connection.commit()
    connection.close()


def create_job(job):
    data = job.model_dump(mode="json")

    row = {
        "job_id": data["job_id"],
        "body": json.dumps(data),
        "status": (job.status or JobStatus.QUEUED).value,
    }

    conn = create_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO jobs (job_id, body, status)
        VALUES (:job_id, :body, :status)
        """,
        row,
    )
    conn.commit()
    conn.close()
    return job.job_id


def get_jobs():
    conn = create_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            job_id,
            status

        FROM jobs
        ORDER BY job_id DESC
        """
    )
    jobs = cursor.fetchall()
    conn.close()
    return jobs

def get_job(job_id):
    conn = create_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT body
        FROM jobs
        WHERE job_id = ?
        """,
        (str(job_id),),
    )

    row = cursor.fetchone()
    conn.close()

    if row is None:
        return None

    data = json.loads(row[0])
    return CreateJob.model_validate(data)

def update_job_status(job_id, status, error=None):
    with closing(create_connection()) as conn:
        with conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT body
                FROM jobs
                WHERE job_id = ?
                """,
                (str(job_id),),
            )

            row = cursor.fetchone()

            if row is None:
                raise ValueError(f"Job not found: {job_id}")

            data = json.loads(row[0])
            data["status"] = status.value
            data["error"] = error

            cursor.execute(
                """
                UPDATE jobs
                SET body = ?, status = ?
                WHERE job_id = ?
                """,
                (
                    json.dumps(data),
                    status.value,
                    str(job_id),
                ),
            )