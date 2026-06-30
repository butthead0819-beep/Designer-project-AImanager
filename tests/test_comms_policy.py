"""Unit tests for the comms_policy matrix.

No app startup, no DB, no fixtures — pure function calls only.
"""

import pytest
from app.services.comms_policy import MessageType, PolicyDecision, Role, policy_decision


# ---------------------------------------------------------------------------
# Allowed flows
# ---------------------------------------------------------------------------

def test_crew_to_contractor_progress_report_allowed():
    d = policy_decision(Role.crew, Role.contractor, MessageType.progress_report)
    assert d.allowed is True
    assert d.requires_review is False


def test_contractor_to_crew_dispatch_order_allowed():
    d = policy_decision(Role.contractor, Role.crew, MessageType.dispatch_order)
    assert d.allowed is True
    assert d.requires_review is False


def test_contractor_to_crew_reject_notice_allowed():
    d = policy_decision(Role.contractor, Role.crew, MessageType.reject_notice)
    assert d.allowed is True
    assert d.requires_review is False


def test_contractor_to_crew_punch_notice_allowed():
    d = policy_decision(Role.contractor, Role.crew, MessageType.punch_notice)
    assert d.allowed is True
    assert d.requires_review is False


def test_client_to_designer_owner_question_allowed():
    d = policy_decision(Role.client, Role.designer, MessageType.owner_question)
    assert d.allowed is True
    assert d.requires_review is False


def test_designer_to_client_designer_answer_allowed():
    d = policy_decision(Role.designer, Role.client, MessageType.designer_answer)
    assert d.allowed is True
    assert d.requires_review is False


def test_system_to_contractor_reminder_allowed():
    d = policy_decision(Role.system, Role.contractor, MessageType.reminder)
    assert d.allowed is True
    assert d.requires_review is False


def test_system_to_designer_reminder_allowed():
    d = policy_decision(Role.system, Role.designer, MessageType.reminder)
    assert d.allowed is True
    assert d.requires_review is False


def test_system_to_crew_reminder_allowed():
    d = policy_decision(Role.system, Role.crew, MessageType.reminder)
    assert d.allowed is True
    assert d.requires_review is False


def test_system_to_contractor_schedule_conflict_allowed():
    d = policy_decision(Role.system, Role.contractor, MessageType.schedule_conflict)
    assert d.allowed is True
    assert d.requires_review is False


def test_system_to_designer_schedule_conflict_allowed():
    d = policy_decision(Role.system, Role.designer, MessageType.schedule_conflict)
    assert d.allowed is True
    assert d.requires_review is False


# ---------------------------------------------------------------------------
# requires_review=True cases (crew-report -> milestone downstream effects)
# ---------------------------------------------------------------------------

def test_system_to_client_milestone_notice_requires_review():
    d = policy_decision(Role.system, Role.client, MessageType.milestone_notice)
    assert d.allowed is True
    assert d.requires_review is True


def test_system_to_client_change_order_notice_requires_review():
    d = policy_decision(Role.system, Role.client, MessageType.change_order_notice)
    assert d.allowed is True
    assert d.requires_review is True


# ---------------------------------------------------------------------------
# Guardrail: crew -> client (owner) is NEVER allowed
# ---------------------------------------------------------------------------

def test_crew_to_client_progress_report_blocked():
    d = policy_decision(Role.crew, Role.client, MessageType.progress_report)
    assert d.allowed is False


def test_crew_to_client_punch_notice_blocked():
    d = policy_decision(Role.crew, Role.client, MessageType.punch_notice)
    assert d.allowed is False


def test_crew_to_client_reminder_blocked():
    d = policy_decision(Role.crew, Role.client, MessageType.reminder)
    assert d.allowed is False


# ---------------------------------------------------------------------------
# Default-deny: unlisted combinations
# ---------------------------------------------------------------------------

def test_client_to_crew_denied():
    d = policy_decision(Role.client, Role.crew, MessageType.owner_question)
    assert d.allowed is False


def test_crew_to_designer_denied():
    d = policy_decision(Role.crew, Role.designer, MessageType.progress_report)
    assert d.allowed is False


def test_designer_to_crew_denied():
    d = policy_decision(Role.designer, Role.crew, MessageType.designer_answer)
    assert d.allowed is False


def test_contractor_to_client_denied():
    d = policy_decision(Role.contractor, Role.client, MessageType.dispatch_order)
    assert d.allowed is False


def test_crew_to_crew_denied():
    d = policy_decision(Role.crew, Role.crew, MessageType.progress_report)
    assert d.allowed is False


def test_client_to_contractor_denied():
    d = policy_decision(Role.client, Role.contractor, MessageType.owner_question)
    assert d.allowed is False


# ---------------------------------------------------------------------------
# String coercion: passing strings instead of enum members
# ---------------------------------------------------------------------------

def test_string_coercion_allowed_flow():
    d = policy_decision("crew", "contractor", "progress_report")
    assert d.allowed is True
    assert d.requires_review is False


def test_string_coercion_blocked_flow():
    d = policy_decision("crew", "client", "progress_report")
    assert d.allowed is False


def test_unknown_string_returns_deny():
    d = policy_decision("nobody", "client", "progress_report")
    assert d.allowed is False
    assert d.requires_review is False


def test_unknown_message_type_returns_deny():
    d = policy_decision(Role.crew, Role.contractor, "telepathy")
    assert d.allowed is False


# ---------------------------------------------------------------------------
# Return type is PolicyDecision
# ---------------------------------------------------------------------------

def test_return_type_is_policy_decision():
    d = policy_decision(Role.crew, Role.contractor, MessageType.progress_report)
    assert isinstance(d, PolicyDecision)
    assert hasattr(d, "allowed")
    assert hasattr(d, "requires_review")
