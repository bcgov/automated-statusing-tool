import redis
from shared.config.settings import RedisSettings


def create_redis_client(settings: RedisSettings | None = None):
    settings = settings or RedisSettings()

    return redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_database,
        password=(
            settings.redis_password.get_secret_value()
            if settings.redis_password else None
        ),
        decode_responses=False,
        socket_connect_timeout=10,
        health_check_interval=30,
    )