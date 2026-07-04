"""設計誠信 Design Trust — FastAPI 進入點。"""
import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

logging.basicConfig(level=logging.INFO)
_log = logging.getLogger("scheduler")

from app.auth import require_user
from app.config import settings
from fastapi import Depends
from app.routers import (
    cases,
    clients,
    costs,
    crew_reports,
    crew_schedule,
    dashboard,
    line_webhook,
    materials,
    me,
    milestones,
    projects,
    punch_items,
    setup_links,
    setup_wizard,
    track,
    uploads,
)

async def _run_daily_reminders() -> None:
    from app.database import AsyncSessionLocal
    from app.services import reminders

    try:
        async with AsyncSessionLocal() as db:
            result = await reminders.send_reminders(db)
        _log.info("daily reminders: %s", {k: v for k, v in result.items() if k != "preview"})
    except Exception:  # noqa: BLE001 — 排程內錯誤不可中斷程序
        _log.exception("daily reminders failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = AsyncIOScheduler(timezone="Asia/Taipei")
    # 每日 08:00 推當天提醒(逾期 / 撞期 / 隔天派工)
    scheduler.add_job(_run_daily_reminders, CronTrigger(hour=8, minute=0), id="daily_reminders")
    scheduler.start()
    _log.info("scheduler started (daily reminders 08:00 Asia/Taipei)")
    app.state.scheduler = scheduler
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="設計誠信 Design Trust API",
    description="室內設計案場管理後端：案場 / 里程碑 / 成本 / 建材 / Line 整合。",
    version="0.1.0",
    lifespan=lifespan,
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
app.include_router(me.router)
app.include_router(dashboard.router, dependencies=_auth)
app.include_router(crew_reports.router, dependencies=_auth)
app.include_router(crew_schedule.router, dependencies=_auth)
app.include_router(clients.router)
app.include_router(projects.router)
app.include_router(milestones.router)
app.include_router(costs.router)
app.include_router(materials.router)
app.include_router(punch_items.router)
app.include_router(uploads.router, dependencies=_auth)
app.include_router(track.router)
app.include_router(line_webhook.router)
app.include_router(setup_wizard.router)  # no require_user — auth is the setup token
app.include_router(setup_links.router, dependencies=_auth)  # 創辦人建預填連結,需登入


@app.get("/health", tags=["meta"])
async def health():
    return {"status": "ok", "env": settings.app_env}
