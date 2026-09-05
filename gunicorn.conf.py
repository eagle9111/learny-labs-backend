"""
Gunicorn production configuration for Learny Labs Backend.
VPS: 6 CPU / 12 GB RAM

Usage (on your VPS):
    gunicorn -c gunicorn.conf.py app.main:app

For local dev continue using:
    uvicorn app.main:app --reload
"""

import multiprocessing

# ---------------------------------------------------------------------------
# Worker Config
# ---------------------------------------------------------------------------
# UvicornWorker supports async / SSE streaming — required for our /chat endpoint.
worker_class = "uvicorn.workers.UvicornWorker"

# Rule: 2 * CPUs + 1 workers. Tailored for 8 vCPU / 24 GB RAM plan.
# 8-9 workers × ~400-500 MB = ~3.5-4.5 GB RAM (plenty of safety margin on 24 GB RAM).
workers = min(9, (multiprocessing.cpu_count() * 2) + 1)

# Threads per worker (kept for safety; async workers handle concurrency internally).
threads = 2

# ---------------------------------------------------------------------------
# Networking
# ---------------------------------------------------------------------------
bind = "0.0.0.0:8000"
backlog = 2048          # max queued connections before refusing new ones

# ---------------------------------------------------------------------------
# Timeouts
# ---------------------------------------------------------------------------
# 300 seconds: must be long enough for a full Gemini stream response (TTS + tools).
timeout = 300

# Graceful shutdown: give live streams up to 30 seconds to finish cleanly.
graceful_timeout = 30

# Keep-alive for HTTP persistent connections.
keepalive = 5

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
accesslog = "-"         # stdout
errorlog = "-"          # stderr
loglevel = "info"
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)sus'

# ---------------------------------------------------------------------------
# Process Management
# ---------------------------------------------------------------------------
# Preload app is set to False to ensure SQLAlchemy async engine and event loops
# are cleanly isolated per worker process without shared socket descriptors.
preload_app = False

# PID file location.
pidfile = "/tmp/gunicorn_learnylabs.pid"

# Restart workers after this many requests (prevents memory leaks).
max_requests = 1000
max_requests_jitter = 100   # Randomize to avoid all workers restarting at once.
