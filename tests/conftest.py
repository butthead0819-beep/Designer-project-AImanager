"""Shared pytest fixtures.

Session-scoped event loop keeps asyncpg connection-pool connections valid
across all async tests — avoids "Future attached to a different loop" errors
that occur when the pool retains connections from a previous function-scoped loop.
"""

import asyncio

import pytest


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()
