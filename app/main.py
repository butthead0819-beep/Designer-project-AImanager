"""設計誠信 Design Trust — FastAPI 進入點。"""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

logging.basicConfig(level=logging.INFO)

from app.auth import require_user
from app.config import settings
from fastapi import Depends
from app.routers import (
    cases,
    clients,
    costs,
    crew_schedule,
    dashboard,
    line_webhook,
    materials,
    milestones,
    projects,
    track,
)

app = FastAPI(
    title="設計誠信 Design Trust API",
    description="室內設計案場管理後端：案場 / 里程碑 / 成本 / 建材 / Line 整合。",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    # demo：允許 cloudflare 臨時通道網域（前台公開網址會變動）
    allow_origin_regex=r"https://[a-z0-9-]+\.trycloudflare\.com",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_auth = [Depends(require_user)]
app.include_router(cases.router)
app.include_router(dashboard.router, dependencies=_auth)
app.include_router(crew_schedule.router, dependencies=_auth)
app.include_router(clients.router)
app.include_router(projects.router)
app.include_router(milestones.router)
app.include_router(costs.router)
app.include_router(materials.router)
app.include_router(track.router)
app.include_router(line_webhook.router)


@app.get("/health", tags=["meta"])
async def health():
    return {"status": "ok", "env": settings.app_env}
