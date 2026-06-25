"""Cloudflare R2（S3 相容）上傳封裝。"""
import asyncio
from typing import BinaryIO

import boto3
from botocore.client import Config

from app.config import settings

_client = None


def _get_client():
    global _client
    if _client is None:
        endpoint = f"https://{settings.r2_account_id}.r2.cloudflarestorage.com"
        _client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            config=Config(signature_version="s3v4"),
            region_name="auto",
        )
    return _client


async def upload_fileobj(fileobj: BinaryIO, key: str, content_type: str | None = None) -> str:
    """上傳檔案到 R2，回傳公開 URL。boto3 為同步，丟到 thread。"""
    extra = {"ContentType": content_type} if content_type else {}

    def _do():
        _get_client().upload_fileobj(fileobj, settings.r2_bucket, key, ExtraArgs=extra)

    await asyncio.to_thread(_do)
    base = settings.r2_public_url.rstrip("/")
    return f"{base}/{key}"
