"""Run isolated security checks without operational credentials or network access.

Usage (from backend): venv/bin/python tests/run_security_checks.py
"""
import os
from pathlib import Path
import socket
import sys

backend = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend))
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
os.environ["DOTENV_DISABLED"] = "1"

import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
from app.core.config import Settings
import app.core.config as config

settings = Settings(
    _env_file=None,
    GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
    DATABASE_URL="postgresql://test:test@127.0.0.1:1/test",
    JWT_SECRET_KEY="test-access-key", JWT_REFRESH_SECRET_KEY="test-refresh-key",
    REDIS_URL="", ENVIRONMENT="production", WHISH_CHANNEL_ID="test", WHISH_SECRET="test",
)
config.get_settings = lambda: settings
for key, value in settings.model_dump().items():
    os.environ[key] = str(value)

def deny_connection(*args, **kwargs):
    raise RuntimeError("Isolated security checks prohibit database/provider connections")

socket.socket.connect = deny_connection
socket.socket.connect_ex = deny_connection

import pytest

checks = [
    "test_security_hardening.py", "test_token_expiry_refresh.py", "test_admin_auth.py",
    "test_distributed_lock.py", "test_support.py", "test_guardrails_service.py",
    "test_minor_safety_and_moderation.py",
]
raise SystemExit(pytest.main([
    "-p", "pytest_asyncio.plugin", "-p", "no:cacheprovider",
    "-o", "asyncio_mode=auto", "-q",
    *[str(backend / "tests" / name) for name in checks],
]))
