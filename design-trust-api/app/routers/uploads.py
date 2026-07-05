"""通用檔案上傳 — POST /api/uploads（後台用，回傳 R2 公開 URL）。

變更單圖示、缺失照片等後台介面共用此端點。R2 未設定時回 400，
讓前端能提示「尚未設定圖片儲存」而非默默失敗。
"""
import uuid

from fastapi import APIRouter, HTTPException, UploadFile, status

from app.config import settings
from app.services import r2_client

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

_FOLDER_WHITELIST = {"change-orders", "punch-items", "misc"}


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_file(file: UploadFile, folder: str = "misc") -> dict:
    if not (settings.r2_public_url and settings.r2_access_key_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "尚未設定圖片儲存（R2）")
    folder = folder if folder in _FOLDER_WHITELIST else "misc"
    key = f"{folder}/{uuid.uuid4()}-{file.filename}"
    url = await r2_client.upload_fileobj(file.file, key, content_type=file.content_type)
    return {"url": url}
