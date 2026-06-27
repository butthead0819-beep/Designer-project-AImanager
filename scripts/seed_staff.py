"""Bootstrap:建立/綁定首位內部成員(統包或設計師),讓他能收工班回報並驗證。

用法(綁定需要對方的 Line userId,可從 webhook log 取得):
  STAFF_NAME=陳統包 STAFF_ROLE=contractor STAFF_LINE_ID=U xxxx \
    PYTHONPATH=. uv run python scripts/seed_staff.py

STAFF_ROLE: contractor(統包)或 designer(設計師)。
未給 STAFF_LINE_ID 也可先建立(之後再補綁)。
"""
import asyncio
import os

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.staff import StaffMember, StaffRole


async def main():
    name = os.environ.get("STAFF_NAME", "統包")
    role = StaffRole(os.environ.get("STAFF_ROLE", "contractor"))
    line_id = os.environ.get("STAFF_LINE_ID") or None

    async with AsyncSessionLocal() as db:
        existing = None
        if line_id:
            existing = (
                await db.execute(select(StaffMember).where(StaffMember.line_user_id == line_id))
            ).scalar_one_or_none()
        if existing:
            existing.name, existing.role, existing.active = name, role, True
            staff = existing
        else:
            staff = StaffMember(name=name, role=role, line_user_id=line_id, active=True)
            db.add(staff)
        await db.commit()
        await db.refresh(staff)
        bound = "已綁定 Line" if staff.line_user_id else "尚未綁定 Line(之後補 STAFF_LINE_ID 再跑一次)"
        print(f"✅ Staff: {staff.name} ({staff.role.value}) — {bound} — id={staff.id}")


if __name__ == "__main__":
    asyncio.run(main())
