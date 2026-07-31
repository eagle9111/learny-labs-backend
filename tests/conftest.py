import pytest
import asyncio

# Setup pytest-asyncio
def pytest_configure(config):
    config.addinivalue_line("markers", "asyncio: mark test as asyncio")
    # Import all models so they register with Base before tests run to prevent mapper compilation failures
    from app.models import user, user_connector, token_blocklist, project, session, project_document, session_memory, session_image, active_board_item, session_board_note, session_transcript

@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()
