from typing import Any
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import Settings

settings = Settings()
s3: Any | None = None
if settings.s3_access_key_id and settings.s3_secret_access_key:
    s3 = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key_id.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_access_key.get_secret_value(),
        region_name="us-east-1",
        config=Config(
            connect_timeout=2,
            read_timeout=10,
            retries={"max_attempts": 1},
            s3={"addressing_style": "path"},
        ),
    )


def object_key(user_id: int, call_id: UUID) -> str:
    return f"recordings/{user_id}/{call_id}.wav"


def ensure_bucket() -> None:
    if s3 is None:
        return
    try:
        s3.head_bucket(Bucket=settings.s3_bucket)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket"):
            raise
        s3.create_bucket(Bucket=settings.s3_bucket)


def has_recording(user_id: int, call_id: UUID) -> bool:
    if s3 is None:
        return False
    try:
        s3.head_object(Bucket=settings.s3_bucket, Key=object_key(user_id, call_id))
        return True
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
            return False
        raise


def read_recording(user_id: int, call_id: UUID) -> bytes:
    if s3 is None:
        raise FileNotFoundError
    response = s3.get_object(Bucket=settings.s3_bucket, Key=object_key(user_id, call_id))
    return response["Body"].read()
