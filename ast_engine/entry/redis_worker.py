# ast_engine/entry/redis_worker.py
# this worker polls redis for jobs and pushes the AstJob to worker
# this is an entry point

import logging

from rq import Queue, Worker

from ast_engine.config.logging_config import setup_logging
from shared.config.settings import RedisSettings
from shared.config.redis import create_redis_client

setup_logging()
logger = logging.getLogger(__name__)


def main():
    settings = RedisSettings()
    redis_client = create_redis_client(settings)

    queue = Queue(
        settings.job_queue,
        connection=redis_client,
    )

    worker = Worker(
        [queue],
        connection=redis_client,
    )

    logger.info("Starting AST worker on queue: %s", queue.name)

    worker.work()


if __name__ == "__main__":
    main()