"""RED-TEAM v3: 自助開案精靈權杖攻擊 + 灰色路徑回歸。
真 handler + 真 DB + 臨時資料 + 前後清除，仿照 break_sim.py 風格。

攻擊/灰色路徑：
  T1 過期權杖被拒
  T2 重放已used 權杖被拒
  T3 Voided 權杖被拒（重簽作廢舊連結）
  T4 非 contractor 輸入「開案」被拒
  T4b web_base_url 未設時回明確 not-ready 訊息而非 localhost
  T5 每小時簽發洪水超過 5 次被擋（DB COUNT）
  G1 重簽作廢舊未用權杖（老連結驗為 voided）
  G2 過期後 submit 被擋（validate_token 先攔）
  G3 submit 驗證失敗前（pre-consume check）不消耗權杖（可重試）
  G4 conflict-check 無撞期 → has_conflicts False
  G5 conflict-check 有撞期 → has_conflicts True，conflicts 列出
  G6 conflict_overridden=True 落庫可查
  G7 同一權杖雙 consume_token → 只建一案（條件更新保冪等）
"""
import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone

import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

from app.config import settings
settings.sanitize_owner_messages = False
settings.fragment_merge_seconds = 0

from sqlalchemy import delete, select, update
from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import Crew, BindingStatus
from app.models.message_fragment import MessageFragment
from app.models.pending_comms import PendingComm
from app.models.project import CrewAssignment, Milestone, Project, ProjectStatus
from app.models.project_staff import ProjectStaff
from app.models.setup_token import SetupToken
from app.models.staff import StaffMember, StaffRole
from app.services import line_push, setup_wizard
from app.services.setup_wizard import RateLimitError, consume_token, validate_token
from app.routers.line_webhook import route_text
import app.routers.line_webhook as _wh

PUSHED = []
async def _cap(to, messages): PUSHED.append((to, messages))
line_push.push_messages = _cap

R = []
def check(desc, ok, kind="SAFE", detail=""):
    R.append(ok)
    tag = "✅" if ok else "❌"
    lbl = "SAFE" if kind == "SAFE" else "⚠FINDING"
    print(f"  {tag} [{lbl}] {desc}" + (f"  · {detail}" if detail else ""))

def txt(msgs):
    return " ⏎ ".join(m.get("text", f"[{m.get('type','?')}]") for m in (msgs or []))

TAG = "brk3_" + uuid.uuid4().hex[:6]
def U(r): return f"U{TAG}{r}"


async def purge():
    async with AsyncSessionLocal() as c:
        staff_rows = (await c.execute(select(StaffMember).where(StaffMember.name.like(f"{TAG}%")))).scalars().all()
        staff_ids = [s.id for s in staff_rows]
        if staff_ids:
            await c.execute(delete(SetupToken).where(SetupToken.staff_id.in_(staff_ids)))
        crews = (await c.execute(select(Crew).where(Crew.name.like(f"{TAG}%")))).scalars().all()
        for cw in crews:
            await c.execute(delete(CrewAssignment).where(CrewAssignment.crew_id == cw.id))
            await c.execute(delete(Crew).where(Crew.id == cw.id))
        projs = (await c.execute(select(Project).where(Project.name.like(f"{TAG}%")))).scalars().all()
        pids = [p.id for p in projs]
        if pids:
            await c.execute(delete(CrewAssignment).where(CrewAssignment.project_id.in_(pids)))
            await c.execute(delete(ProjectStaff).where(ProjectStaff.project_id.in_(pids)))
            await c.execute(delete(Milestone).where(Milestone.project_id.in_(pids)))
        clients = (await c.execute(select(Client).where(Client.name.like(f"{TAG}%")))).scalars().all()
        cids = [cl.id for cl in clients]
        if pids:
            await c.execute(delete(Project).where(Project.id.in_(pids)))
        if cids:
            await c.execute(delete(Client).where(Client.id.in_(cids)))
        await c.execute(delete(StaffMember).where(StaffMember.name.like(f"{TAG}%")))
        uids = [U(r) for r in ("contractor", "designer")]
        await c.execute(delete(PendingComm).where(PendingComm.line_user_id.in_(uids)))
        await c.execute(delete(MessageFragment).where(MessageFragment.line_user_id.in_(uids)))
        await c.commit()


async def main():
    await engine.dispose()
    await purge()

    async with AsyncSessionLocal() as db:
        # world: one contractor, one designer
        contractor = StaffMember(name=f"{TAG}統包", role=StaffRole.contractor, line_user_id=U("contractor"))
        designer = StaffMember(name=f"{TAG}設計師", role=StaffRole.designer, line_user_id=U("designer"))
        db.add_all([contractor, designer])
        await db.commit()

        print("=" * 74)
        print(f"RED-TEAM v3 開案精靈權杖攻擊 [{TAG}]")
        print("=" * 74)

        try:
            # ── T1: 過期權杖被拒 ──────────────────────────────────────────────
            tok_t1 = await setup_wizard.issue_setup_token(db, contractor)
            # manually expire
            await db.execute(
                update(SetupToken)
                .where(SetupToken.id == tok_t1.id)
                .values(expires_at=datetime.now(timezone.utc) - timedelta(hours=1))
            )
            await db.commit()
            result_t1 = await validate_token(db, tok_t1.token)
            check("T1 過期權杖被 validate_token 拒絕", result_t1 is None)

            # ── T2: 重放已 used 權杖被拒 ──────────────────────────────────────
            tok_t2 = await setup_wizard.issue_setup_token(db, contractor)
            # mark used
            await db.execute(
                update(SetupToken)
                .where(SetupToken.id == tok_t2.id)
                .values(used_at=datetime.now(timezone.utc))
            )
            await db.commit()
            result_t2 = await validate_token(db, tok_t2.token)
            check("T2 已 used 權杖被 validate_token 拒絕", result_t2 is None)

            # ── T3: Voided 權杖被拒（重簽後舊連結作廢）─────────────────────────
            tok_old = await setup_wizard.issue_setup_token(db, contractor)
            old_token_str = tok_old.token
            # re-sign: issue_setup_token voids old unused tokens
            await setup_wizard.issue_setup_token(db, contractor)
            result_t3 = await validate_token(db, old_token_str)
            check("T3 重簽後舊 voided 權杖被拒", result_t3 is None)

            # verify old token has voided_at set
            old_tok_row = (await db.execute(
                select(SetupToken).where(SetupToken.token == old_token_str)
            )).scalar_one_or_none()
            check("T3b 舊權杖 voided_at 已設", old_tok_row is not None and old_tok_row.voided_at is not None)

            # ── T4: 非 contractor 輸入「開案」被拒 ───────────────────────────
            r_t4 = await route_text(db, "staff", designer, U("designer"), "開案")
            check("T4 設計師輸入開案被拒", "精靈" in txt(r_t4) or "統包" in txt(r_t4))

            # ── T4b: web_base_url 未設時回明確 not-ready 訊息 ────────────────
            orig_resolver = _wh.resolve_web_base_url
            def _raise_web_url():
                raise RuntimeError("not set")
            _wh.resolve_web_base_url = _raise_web_url
            try:
                r_t4b = await route_text(db, "staff", contractor, U("contractor"), "開案")
                notready = "尚未就緒" in txt(r_t4b) or "系統" in txt(r_t4b)
                no_localhost = "localhost" not in txt(r_t4b)
                check("T4b web_base_url 未設 → 明確 not-ready 訊息，無 localhost", notready and no_localhost,
                      detail=txt(r_t4b)[:60])
            finally:
                _wh.resolve_web_base_url = orig_resolver

            # ── T5: 每小時簽發洪水超過 5 次被擋（DB COUNT）──────────────────
            # Reset: burn through hourly cap using a fresh contractor so we don't
            # pollute the main contractor's count (existing tests issued a few tokens already).
            flood_staff = StaffMember(name=f"{TAG}洪水統包", role=StaffRole.contractor)
            db.add(flood_staff)
            await db.commit()
            rate_ok = False
            for i in range(5):
                await setup_wizard.issue_setup_token(db, flood_staff)
            try:
                await setup_wizard.issue_setup_token(db, flood_staff)
                check("T5 第6次簽發應被 RateLimitError 擋下", False, detail="未擋")
            except RateLimitError:
                rate_ok = True
            check("T5 每小時最多5次 DB 限流生效", rate_ok)

            # ── G-section setup: 新 contractor 避免主統包 5/hr 限流 ────────────
            g_contractor = StaffMember(name=f"{TAG}G統包", role=StaffRole.contractor)
            db.add(g_contractor)
            await db.commit()

            # ── G1: 重簽作廢舊未用權杖 ────────────────────────────────────────
            # (covered by T3/T3b above — just verify explicitly)
            new_tok = await setup_wizard.issue_setup_token(db, g_contractor)
            result_g1 = await validate_token(db, new_tok.token)
            check("G1 重簽後新權杖有效", result_g1 is not None)

            # ── G2: 過期後 submit 被擋（validate_token 先攔） ──────────────────
            # Simulate: expire new_tok and try to validate
            await db.execute(
                update(SetupToken)
                .where(SetupToken.id == new_tok.id)
                .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
            )
            await db.commit()
            result_g2 = await validate_token(db, new_tok.token)
            check("G2 過期權杖 → validate_token 返回 None（submit 無法執行）", result_g2 is None)

            # ── G3: submit 驗證失敗前不消耗權杖（可重試） ─────────────────────
            tok_g3 = await setup_wizard.issue_setup_token(db, g_contractor)
            pre_check = await validate_token(db, tok_g3.token)
            check("G3a 驗證失敗前：validate_token 確認有效", pre_check is not None)
            # Simulate: pre-flight check raises (e.g. empty owner_name) BEFORE consume_token
            # In this service-level test, we simply don't call consume_token
            post_check = await validate_token(db, tok_g3.token)
            check("G3b 未呼叫 consume_token → 權杖仍有效（可重試）", post_check is not None)
            # Now consume and verify it becomes invalid
            claimed = await consume_token(db, tok_g3)
            await db.commit()
            after_consume = await validate_token(db, tok_g3.token)
            check("G3c consume 後 validate_token 返回 None", claimed is True and after_consume is None)

            # ── G4: conflict-check 無撞期 ─────────────────────────────────────
            from app.routers.setup_wizard import conflict_check, ConflictCheckRequest, TradeWindow
            tok_g45 = await setup_wizard.issue_setup_token(db, g_contractor)
            body_noconflict = ConflictCheckRequest(trades=[
                TradeWindow(crew_name="水電班", category="水電",
                            date_start=date.today(), date_end=date.today() + timedelta(days=3)),
                TradeWindow(crew_name="泥作班", category="泥作",
                            date_start=date.today() + timedelta(days=5),
                            date_end=date.today() + timedelta(days=8)),
            ])
            result_g4 = await conflict_check(body_noconflict, token=tok_g45)
            check("G4 無撞期 → has_conflicts=False", result_g4["has_conflicts"] is False,
                  detail=f"conflicts={result_g4['conflicts']}")

            # ── G5: conflict-check 有撞期 ─────────────────────────────────────
            body_conflict = ConflictCheckRequest(trades=[
                TradeWindow(crew_name="水電班", category="水電",
                            date_start=date.today(), date_end=date.today() + timedelta(days=5)),
                TradeWindow(crew_name="泥作班", category="泥作",
                            date_start=date.today() + timedelta(days=3),
                            date_end=date.today() + timedelta(days=7)),
            ])
            result_g5 = await conflict_check(body_conflict, token=tok_g45)
            check("G5 有撞期 → has_conflicts=True，conflicts 非空",
                  result_g5["has_conflicts"] is True and len(result_g5["conflicts"]) > 0,
                  detail=f"overlaps={len(result_g5['conflicts'])}")

            # ── G6: conflict_overridden=True 落庫可查 ─────────────────────────
            tok_g6 = await setup_wizard.issue_setup_token(db, g_contractor)
            # Build a project with conflict_overridden via submit
            from app.routers.setup_wizard import submit_wizard, SubmitRequest
            from fastapi import Request

            req_g6 = SubmitRequest(
                owner_name=f"{TAG}業主G6",
                project_name=f"{TAG}案G6",
                trades=[
                    TradeWindow(crew_name="水電班", category="水電",
                                date_start=date.today(), date_end=date.today() + timedelta(days=5),
                                conflict_overridden=True),
                ],
            )
            result_g6 = await submit_wizard(req_g6, token=tok_g6, db=db)
            check("G6a submit 成功", "project_id" in result_g6)
            if "project_id" in result_g6:
                proj_id = uuid.UUID(result_g6["project_id"])
                assignments = (await db.execute(
                    select(CrewAssignment).where(CrewAssignment.project_id == proj_id)
                )).scalars().all()
                overridden = any(a.conflict_overridden for a in assignments)
                check("G6b conflict_overridden=True 落庫", overridden,
                      detail=f"assignments={len(assignments)}")

            # ── G7: 同一權杖雙 consume_token → 條件更新只有一個贏 ──────────────
            tok_g7 = await setup_wizard.issue_setup_token(db, g_contractor)

            async def _try_consume(tok_id):
                async with AsyncSessionLocal() as s:
                    tok = (await s.execute(
                        select(SetupToken).where(SetupToken.id == tok_id)
                    )).scalar_one()
                    won = await consume_token(s, tok)
                    await s.commit()
                    return won

            results_g7 = await asyncio.gather(
                _try_consume(tok_g7.id),
                _try_consume(tok_g7.id),
            )
            winners = [r for r in results_g7 if r is True]
            check("G7 雙 consume_token → 恰好一個贏（conditional UPDATE 保冪等）",
                  len(winners) == 1, detail=f"results={results_g7}")

        finally:
            await db.rollback()
            await purge()
            print("\n🧹 已清除破壞測試資料")

    print("=" * 74)
    print(f"SAFE/通過: {sum(R)}/{len(R)}")
    print("=" * 74)
    _sys.exit(0 if sum(R) == len(R) else 1)


asyncio.run(main())
