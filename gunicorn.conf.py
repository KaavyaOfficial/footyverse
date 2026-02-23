import multiprocessing
import os

# Gunicorn Configuration settings
# https://docs.gunicorn.org/en/stable/settings.html

# The socket to bind
bind = "0.0.0.0:" + os.environ.get("PORT", "5000")

# IMPORTANT THREADING NOTE FOR PULSE11 MVP:
# Pulse11 contains an embedded background thread `match_simulator` inside `app.py`.
# If `workers > 1`, multiple simulators will run simultaneously, causing duplicate events.
# For this MVP, we enforce 1 worker process but allow multiple threads for concurrency.
# In a real production deployment, decouple the background simulator to a separate clock process or cron.
workers = 1

# Threads per worker process
# (CPU count * 2) + 1 is standard for I/O bound tasks
threads = multiprocessing.cpu_count() * 2 + 1

# Timeout for workers
timeout = 120

# Logging
accesslog = "-" # Stdout
errorlog = "-"  # Stderr
loglevel = "info"
