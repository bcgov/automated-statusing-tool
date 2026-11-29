# ast/ast_engine/storage/reader.py

import json
from pathlib import Path
from urllib.parse import urlparse
import boto3

from ast_engine.config.settings import Settings

def read_from_uri(uri: str) -> str:
    """
    Reads text content from an S3 URI (s3://...) or a local file URI/path.
    """
    parsed = urlparse(uri)
    settings = Settings()

    if parsed.scheme == "s3":
        bucket = parsed.netloc
        key = parsed.path.lstrip("/")
        
        client = boto3.client(
            "s3",
            aws_access_key_id=settings.results_s3_access_id,
            aws_secret_access_key=settings.results_s3_key.get_secret_value() if settings.results_s3_key else None,
            endpoint_url=settings.results_s3_endpoint_url,
            use_ssl=settings.s3_use_ssl,
        )
        response = client.get_object(Bucket=bucket, Key=key)
        return response["Body"].read().decode("utf-8")
    
    elif parsed.scheme == "file" or not parsed.scheme:
        path = Path(parsed.path) if parsed.scheme == "file" else Path(uri)
        if not path.is_absolute() and settings.results_local_root:
            path = Path(settings.results_local_root).resolve() / uri.lstrip("/")
        return path.read_text(encoding="utf-8")
    
    else:
        raise ValueError(f"Unsupported URI scheme: {parsed.scheme}")

def read_aoi_from_storage(uri: str) -> dict:
    """
    Reads and parses the AOI GeoJSON dictionary from storage given its URI.
    """
    content = read_from_uri(uri)
    return json.loads(content)