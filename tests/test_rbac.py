"""Unit tests locking in the RBAC role-gating logic in app/auth.py."""
import pytest
from fastapi import HTTPException

from app.auth import current_staff, require_role
from app.models.staff import StaffMember, StaffRole


async def test_require_role_allows_when_staff_none():
    guard = require_role(StaffRole.designer)
    result = await guard(staff=None)
    assert result is None


async def test_require_role_allows_matching_role():
    staff = StaffMember(name="Amy", role=StaffRole.designer, email="amy@example.com")
    guard = require_role(StaffRole.designer)
    result = await guard(staff=staff)
    assert result is staff


async def test_require_role_forbids_wrong_role():
    staff = StaffMember(name="Bob", role=StaffRole.contractor, email="bob@example.com")
    guard = require_role(StaffRole.designer)
    with pytest.raises(HTTPException) as exc:
        await guard(staff=staff)
    assert exc.value.status_code == 403


async def test_current_staff_none_when_no_user():
    result = await current_staff(user=None, db=None)
    assert result is None
