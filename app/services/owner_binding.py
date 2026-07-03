"""Owner (client) Line binding lifecycle.

generate_code      — create/replace a per-project binding code
try_owner_bind     — unknown-user branch: match code, bind client
handle_owner_text  — client-branch: unbind confirm/cancel + attach second project
send_completion_farewell — push thank-you when a project completes with no other active projects
"""
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.project import Project, ProjectStatus
from app.repositories.pending_comms import pop_pending, set_pending
from app.services import line_push, onboarding
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_UNBIND_KIND = "owner_unbind"


async def generate_code(db: AsyncSession, project: Project) -> str:
    """Generate a 6-char uppercase code and store it on the project (regenerating replaces)."""
    code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
    project.owner_binding_code = code
    await db.commit()
    return code


async def try_owner_bind(db: AsyncSession, line_user_id: str, code: str) -> list[dict] | None:
    """Unknown-user branch: check owner binding codes after crew-code miss.

    Returns a list[dict] reply (returned to webhook, NOT pushed) or None if no match.
    """
    project = (
        await db.execute(
            select(Project).where(Project.owner_binding_code == code)
        )
    ).scalar_one_or_none()
    if project is None:
        return None

    client = await db.get(Client, project.client_id)
    if client is None:
        return None

    if client.line_user_id and client.line_user_id != line_user_id:
        return [line_push.text_msg("此案場的業主帳號已綁定其他 Line 帳號，無法重複綁定。如有疑問請聯繫設計公司。")]

    client.line_user_id = line_user_id
    project.owner_binding_code = None
    await db.commit()
    return [line_push.text_msg(
        f"綁定成功！歡迎您，{client.name}。\n\n" + onboarding.OWNER_GUIDE
    )]


async def handle_owner_text(
    db: AsyncSession, client: "Client", line_user_id: str, text: str
) -> list[dict] | None:
    """Client-branch handler: unbind confirm/cancel + attach second project.

    Called BEFORE owner_qa so lifecycle commands win. Returns list[dict] or None (fall through).
    """
    stripped = text.strip()

    # (a) Check for pending unbind first
    pending_ref = await pop_pending(db, line_user_id, _UNBIND_KIND)
    if pending_ref is not None:
        if stripped == "確定解除":
            client.line_user_id = None
            await db.commit()
            return [line_push.text_msg("已解除綁定。如日後需再次接收通知，請向設計公司索取綁定碼重新綁定。感謝您的信任！")]
        # Any other text cancels the pending unbind
        return [line_push.text_msg("已取消解除綁定操作。")]

    # (b) Unbind request
    if stripped == "解除綁定":
        await set_pending(db, line_user_id, _UNBIND_KIND, str(client.id))
        return [line_push.text_msg("確定要解除綁定嗎？解除後將不再收到案場通知（保固期間的問題仍可聯繫設計公司）。\n\n請回覆「確定解除」確認，或傳送其他訊息取消。")]

    # (c) Attach second project: try to match owner_binding_code
    code = stripped.upper()
    if len(code) == 6 and all(c in _CODE_ALPHABET for c in code):
        project = (
            await db.execute(
                select(Project).where(Project.owner_binding_code == code)
            )
        ).scalar_one_or_none()
        if project is not None:
            # A8: scope guard — refuse if the project already belongs to a different bound client
            target_client = await db.get(Client, project.client_id)
            if (
                target_client is not None
                and target_client.line_user_id is not None
                and target_client.line_user_id != line_user_id
            ):
                return [line_push.text_msg("此案場已由其他帳號管理,如有疑問請聯繫設計公司。")]
            project.client_id = client.id
            project.owner_binding_code = None
            await db.commit()
            await db.refresh(client)
            # List all projects belonging to this client
            projects = (
                await db.execute(
                    select(Project).where(Project.client_id == client.id)
                )
            ).scalars().all()
            proj_lines = "\n".join(f"• {p.name}" for p in projects)
            return [line_push.text_msg(f"已將案場「{project.name}」加入您的帳號。\n\n您目前管理的案場：\n{proj_lines}")]

    # (d) Fall through to owner_qa / general chat
    return None


async def send_completion_farewell(db: AsyncSession, project: Project) -> None:
    """Push a thank-you farewell when a project completes and client has no other active projects."""
    client = await db.get(Client, project.client_id)
    if client is None or not client.line_user_id:
        return

    # Count other non-completed projects for this client (exclude this project)
    other_active = (
        await db.execute(
            select(Project).where(
                Project.client_id == client.id,
                Project.id != project.id,
                Project.status != ProjectStatus.completed,
            )
        )
    ).scalars().all()

    if other_active:
        return

    farewell = (
        f"感謝您對「{project.name}」的信任與支持，案場已圓滿完成 🎉\n\n"
        "若日後有任何保固問題，歡迎隨時透過此帳號聯繫我們。\n"
        "如不再需要接收通知，可回覆「解除綁定」停止；保固期間的問題仍隨時歡迎詢問。"
    )
    await dispatch(
        Role.system,
        Role.client,
        MessageType.milestone_notice,
        [line_push.text_msg(farewell)],
        to=client.line_user_id,
    )
