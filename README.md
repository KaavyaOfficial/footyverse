# Pulse11: Live Football Reaction Engine

Pulse11 is a real-time football reaction application built with Flask. Users can predict match events in real-time, earn points, build streaks, and compete on the global and match-specific leaderboards.

## Features

- **Live Scoring & Simulator**: A background engine (embedded in the Flask MVP) simulates minute-by-minute action, generating corners, fouls, shots, and goals.
- **Dynamic Prediction Windows**: Short-lived windows allow users to predict "What happens next?" with realistic token costs and dynamic point multipliers based on streaks.
- **Dual Leaderboards**: Server-rendered global and match leaderboards auto-refreshing out-of-the-box.
- **Premium UI**: Custom CSS delivering a dark stadium theme with glassmorphism and neon accents (No JS required for core functions).
- **Security Hardened**: Includes username-session pinning, custom CSRF protection tokens, in-memory route rate-limiting, and strict server-side validation.

## Recommended Folder Layout

```text
pulse11/
├── app.py                  # Core Flask application & Simulator
├── db_schema.sql           # Target schema
├── gunicorn.conf.py        # Gunicorn production configuration
├── Procfile                # Heroku/PaaS deployment hook
├── requirements.txt        # Python dependencies
├── static/
│   └── style.css           # Premium vanilla CSS styling
└── templates/
    ├── base.html           # Layout wrapper
    ├── index.html          # Match listing
    ├── login.html          # Authentication 
    ├── match.html          # Live match dashboard
    └── leaderboard.html    # Global / Match leaderboards
```

## Running Locally (Development)

1. **Install Dependencies**
   ```bash
   pip install -r requirements.txt
   ```

2. **Initialize the Database**
   The application automatically initializes `pulse11.db` on first run based on `schema.sql`. Make sure `schema.sql` is present in the root directory.

3. **Run the Flask Development Server**
   ```bash
   python app.py
   ```
   *Note: `app.py` is configured with `use_reloader=False` to prevent the background simulator thread from firing twice during development.*

4. **Access the App**
   Open `http://localhost:5000` in your browser.

## Deployment (Production)

This application is ready to be deployed on platforms like Heroku, Render, or a VPS using Gunicorn.

### Environment Variables

You can configure the following environment variables:

- `SECRET_KEY`: A strong, random string for session signing.
- `DB_PATH`: Path to the SQLite database (default: `pulse11.db`).
- `PORT`: The port for Gunicorn to bind to (default: `5000`).
- `REFRESH_INTERVAL`: Simulation engine tick speed in seconds (default: `5`).

### Running with Gunicorn

The provided `gunicorn.conf.py` restricts the worker count to `1` by default. 

```bash
gunicorn -c gunicorn.conf.py app:app
```

> **⚠️ IMPORTANT THREADING NOTE**: 
> For this MVP, the `match_simulator` runs as a background daemon thread initiated at the bottom of `app.py`. 
> If you deploy this with a WSGI server (like Gunicorn) using multiple worker processes (`workers > 1`), **multiple instances of the simulator will run concurrently**, leading to duplicate events and overlapping prediction windows.
>
> **Production Fix**: Ensure Gunicorn runs with exactly `1` worker (handled in `gunicorn.conf.py`), OR decouple the `match_simulator` into its own separate worker process (e.g., using Celery or a standalone clock process) before scaling the web workers.
