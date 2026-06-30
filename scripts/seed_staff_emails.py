"""Idempotent email alignment for StaffMember records.

Matches each StaffMember by name and sets their .email field so that
current_staff() can resolve login accounts.  Emails are always supplied by
the operator at runtime — never hardcoded here.

Usage (three ways to supply mappings):

  # 1. --json flag
  PYTHONPATH=. uv run python scripts/seed_staff_emails.py \
    --json '{"陳統包": "contractor@example.com", "林設計師": "designer@example.com"}'

  # 2. STAFF_EMAIL_MAPPINGS env var (JSON object)
  STAFF_EMAIL_MAPPINGS='{"陳統包": "contractor@example.com"}' \
    PYTHONPATH=. uv run python scripts/seed_staff_emails.py

  # 3. Pipe JSON via stdin
  echo '{"陳統包": "contractor@example.com"}' | \
    PYTHONPATH=. uv run python scripts/seed_staff_emails.py

Running the script twice with the same mapping is safe (idempotent).
"""
import asyncio
import json
import os
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.staff import StaffMember


async def align_staff_emails(db: AsyncSession, mappings: dict[str, str]) -> list[dict]:
    """Set StaffMember.email for each name->email pair in *mappings*.

    Emails are normalised to strip().lower() to match current_staff()'s ilike query.
    Running twice with the same input is idempotent (same final state, no duplicates).

    Returns a list of result dicts (one per mapping entry) with keys:
      name, status ("updated" | "unchanged" | "not_found"), id, email.
    """
    results: list[dict] = []
    for name, raw_email in mappings.items():
        email = raw_email.strip().lower()
        row = await db.execute(select(StaffMember).where(StaffMember.name == name))
        staff = row.scalar_one_or_none()
        if staff is None:
            results.append({"name": name, "status": "not_found"})
            print(f"  ⚠️  Staff not found: {name!r}")
            continue
        prev = staff.email
        staff.email = email
        results.append(
            {
                "name": name,
                "id": str(staff.id),
                "email": email,
                "status": "unchanged" if prev == email else "updated",
            }
        )
    await db.commit()
    for r in results:
        if r["status"] == "updated":
            print(f"  ✅ {r['name']} → {r['email']}  (id={r['id']})")
        elif r["status"] == "unchanged":
            print(f"  ✔  {r['name']} already {r['email']}  (id={r['id']})")
    return results


def _load_mappings() -> dict[str, str]:
    """Resolve email mappings from CLI args, env, or stdin (in that order)."""
    # 1. --json <arg>
    args = sys.argv[1:]
    if "--json" in args:
        idx = args.index("--json")
        if idx + 1 < len(args):
            return json.loads(args[idx + 1])
        raise SystemExit("--json flag requires a JSON argument")

    # 2. STAFF_EMAIL_MAPPINGS env var
    env_val = os.environ.get("STAFF_EMAIL_MAPPINGS", "").strip()
    if env_val:
        return json.loads(env_val)

    # 3. stdin
    if not sys.stdin.isatty():
        return json.loads(sys.stdin.read())

    raise SystemExit(
        "Supply mappings via --json '{...}', STAFF_EMAIL_MAPPINGS env var, or stdin JSON."
    )


async def main() -> None:
    mappings = _load_mappings()
    print(f"Aligning {len(mappings)} email mapping(s)…")
    async with AsyncSessionLocal() as db:
        await align_staff_emails(db, mappings)
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
