import os
import sys
from pathlib import Path

# Ensure backend root is on sys.path
backend_dir = str(Path(__file__).resolve().parent.parent)
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from dotenv import load_dotenv
env_file = Path(__file__).resolve().parent.parent / ".env"
if env_file.exists():
    load_dotenv(env_file)

import pytest
import asyncio

# Setup pytest-asyncio
def pytest_configure(config):
    config.addinivalue_line("markers", "asyncio: mark test as asyncio")
    from app.models import user, user_connector, token_blocklist, project, session, project_document, session_memory, session_image, active_board_item, session_board_note, session_transcript, quiz

@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()

@pytest.fixture(autouse=True)
async def dispose_engine_pool():
    yield
    try:
        from app.db.connection import engine
        await engine.dispose()
    except Exception:
        pass
