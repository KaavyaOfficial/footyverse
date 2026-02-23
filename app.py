import os
import sqlite3
import threading
import time
import random
import secrets
import sys
import logging
from typing import Optional, Dict, Any, List
from functools import wraps

from flask import Flask, render_template, request, session, redirect, url_for, flash, g, abort, make_response, current_app

app = Flask(__name__)
# In production, use a secure secret key via environment variables
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev_secret_key_pulse11_secure')
app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

DATABASE = os.environ.get('DB_PATH', 'pulse11.db')
REFRESH_INTERVAL = int(os.environ.get('REFRESH_INTERVAL', 5))

# --- Logging setup ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# --- Production Threading Note ---
# IMPORTANT: When running with Gunicorn (or multiple WSGI workers), the background 
# `match_simulator` thread initialized at the bottom of this file will start per worker.
# This leads to multiple events and overlapping prediction windows.
# In a true production environment, the simulator MUST be decoupled into a separate 
# worker process (e.g. Celery beat, a separate script, or ensuring `--workers 1` with `--threads X`).

# --- Security: Rate Limiting ---
RATE_LIMITS: Dict[str, List[float]] = {}
RATE_LIMIT_MAX_REQUESTS = 5
RATE_LIMIT_WINDOW_SEC = 10

# --- Database setup ---
def get_db() -> sqlite3.Connection:
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception: Optional[BaseException]):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    try:
        with app.app_context():
            db = get_db()
            with current_app.open_resource('schema.sql', mode='r') as f:
                db.cursor().executescript(f.read())
            db.commit()
    except Exception as e:
        # Avoid error if running in shell before context or no schema.sql
        print(f"Error initializing DB: {e}")
        pass

# Force app context for init
with app.app_context():
    db = get_db()
    # Basic check if users table exists, if not run init
    cursor = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
    if not cursor.fetchone():
        with open('schema.sql', mode='r') as f:
            db.cursor().executescript(f.read())
        db.commit()
    
# --- Authentication Decorator and Context Processors ---
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login', next=request.url))
        return f(*args, **kwargs)
    return decorated_function

@app.context_processor
def inject_user() -> Dict[str, Any]:
    user = None
    if 'user_id' in session:
        db = get_db()
        cur = db.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],))
        user = cur.fetchone()
    
    # Also inject a new CSRF token if one is not in session
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(16)
        
    return dict(current_user=user, csrf_token=session.get('csrf_token'))

# CSRF verification helper
def verify_csrf():
    token = session.get('csrf_token')
    if not token or token != request.form.get('csrf_token'):
        abort(400, "Invalid CSRF token")

# Globals Hooks for Security
@app.before_request
def check_csrf():
    if request.method == 'POST':
        verify_csrf()

@app.after_request
def add_security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'none'; object-src 'none'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com;"
    return response

# --- Background Simulator ---
EVENT_TYPES = ['CORNER', 'SHOT', 'FOUL', 'YELLOW_CARD', 'CROSS', 'FREE_KICK']
QUESTIONS = [
    ("What will happen next?", "Corner Kick", "Foul", "Throw In", "Shot on Target"),
    ("Who will win the next duel?", "Home Defender", "Away Attacker", "Midfielder", "Goalkeeper"),
    ("Next major event?", "Goal", "Yellow Card", "VAR Check", "Substitution")
]

def generate_csrf_token():
    return secrets.token_hex(16)

def match_simulator():
    """Background daemon simulating match events and prediction windows for LIVE matches."""
    while True:
        try:
            # We must use a new connection inside the thread since sqlite connections can't be shared across threads easily
            conn = sqlite3.connect(DATABASE)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # 1. Update match minute for LIVE matches
            cursor.execute("UPDATE matches SET match_minute = match_minute + 1 WHERE status = 'LIVE'")
            
            # Fetch active matches
            cursor.execute("SELECT id, match_minute FROM matches WHERE status = 'LIVE'")
            live_matches = cursor.fetchall()
            
            for match in live_matches:
                match_id = match['id']
                minute = match['match_minute']
                
                # End match if it reaches 90
                if minute >= 90:
                    cursor.execute("UPDATE matches SET status = 'FINISHED' WHERE id = ?", (match_id,))
                    cursor.execute("INSERT INTO events (match_id, event_type, minute, description) VALUES (?, ?, ?, ?)",
                                   (match_id, 'FULL_TIME', minute, "Match Finished. Full Time."))
                    continue

                # 2. Randomly insert match events (20% chance per minute)
                if random.random() < 0.2:
                    event_type = random.choice(EVENT_TYPES)
                    desc = f"{event_type.replace('_', ' ').title()} - Action on the field."
                    cursor.execute("INSERT INTO events (match_id, event_type, minute, description) VALUES (?, ?, ?, ?)",
                                   (match_id, event_type, minute, desc))
                
                # 3. Handle Prediction Windows
                
                # 3a. Close OPEN windows that are older than 30 seconds
                cursor.execute("SELECT id FROM prediction_windows WHERE match_id = ? AND status = 'OPEN' AND (julianday(CURRENT_TIMESTAMP) - julianday(opened_at)) * 86400 > 30", (match_id,))
                to_close = cursor.fetchall()
                for w in to_close:
                    cursor.execute("UPDATE prediction_windows SET status = 'CLOSED', closed_at = CURRENT_TIMESTAMP WHERE id = ?", (w['id'],))
                    
                # 3b. Resolve CLOSED windows that are older than 5 seconds from close (simulate play out)
                cursor.execute("SELECT id FROM prediction_windows WHERE match_id = ? AND status = 'CLOSED' AND (julianday(CURRENT_TIMESTAMP) - julianday(closed_at)) * 86400 > 5", (match_id,))
                to_resolve = cursor.fetchall()
                for w in to_resolve:
                    resolve_window(cursor, w['id'])
                    
                # 3c. Open new prediction window if no OPEN or CLOSED windows exist (randomly, roughly every 30s)
                cursor.execute("SELECT count(*) as cnt FROM prediction_windows WHERE match_id = ? AND status IN ('OPEN', 'CLOSED')", (match_id,))
                active_windows = cursor.fetchone()['cnt']
                if active_windows == 0 and random.random() < 0.3:
                    q = random.choice(QUESTIONS)
                    cursor.execute("""
                        INSERT INTO prediction_windows 
                        (match_id, question, option_a, option_b, option_c, option_d)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (match_id, q[0], q[1], q[2], q[3], q[4]))
            
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"Simulator Error: {e}")
        
        # Sleep for a "tick". To simulate faster, we can do 5 seconds representing a minute
        time.sleep(REFRESH_INTERVAL)

def resolve_window(cursor: sqlite3.Cursor, window_id: int):
    # Randomly select correct option
    options = ['A', 'B', 'C', 'D']
    correct = random.choice(options)
    
    # Update window status
    cursor.execute("UPDATE prediction_windows SET status = 'RESOLVED', correct_option = ? WHERE id = ?", (correct, window_id))
    
    # Fetch all predictions for this window
    cursor.execute("SELECT id, user_id, selected_option FROM predictions WHERE window_id = ? AND processed = 0", (window_id,))
    predictions = cursor.fetchall()
    
    for p in predictions:
        pred_id = p['id']
        user_id = p['user_id']
        selected = p['selected_option']
        
        # Fetch user
        cursor.execute("SELECT tokens, points, streak FROM users WHERE id = ?", (user_id,))
        user = cursor.fetchone()
        if not user:
            continue
            
        streak = user['streak']
        if selected == correct:
            # CORRECT prediction
            new_streak = streak + 1
            multiplier = 1.0 + min(new_streak, 5) * 0.2 # Max 2x
            points_gained = int(10 * multiplier)
            tokens_back = 3 # Net +1 token (cost 2)
            
            cursor.execute("""
                UPDATE users SET 
                    tokens = tokens + ?, 
                    points = points + ?, 
                    streak = ? 
                WHERE id = ?
            """, (tokens_back, points_gained, new_streak, user_id))
            
            cursor.execute("UPDATE predictions SET points_earned = ?, processed = 1 WHERE id = ?", (points_gained, pred_id))
        else:
            # WRONG prediction
            cursor.execute("UPDATE users SET streak = 0 WHERE id = ?", (user_id,))
            cursor.execute("UPDATE predictions SET points_earned = 0, processed = 1 WHERE id = ?", (pred_id,))

# Start background thread
simulator_thread = threading.Thread(target=match_simulator, daemon=True)
simulator_thread.start()


# --- Routes ---

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        if not username:
            flash("Username is required", "error")
            return redirect(url_for('login'))
            
        db = get_db()
        cur = db.execute("SELECT id FROM users WHERE username = ?", (username,))
        user = cur.fetchone()
        
        if not user:
            # Register on the fly
            cur = db.execute("INSERT INTO users (username) VALUES (?)", (username,))
            db.commit()
            user_id = cur.lastrowid
        else:
            user_id = user['id']
            
        session['user_id'] = user_id
        flash(f"Welcome to Pulse11, {username}!", "success")
        return redirect(url_for('index'))
        
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
@login_required
def index():
    db = get_db()
    cur = db.execute("SELECT * FROM matches ORDER BY status ASC, id DESC")
    matches = cur.fetchall()
    return render_template('index.html', matches=matches)

@app.route('/match/<int:match_id>')
@login_required
def match_view(match_id):
    db = get_db()
    match_cur = db.execute("SELECT * FROM matches WHERE id = ?", (match_id,))
    match = match_cur.fetchone()
    if not match:
        abort(404)
        
    # Events
    events_cur = db.execute("SELECT * FROM events WHERE match_id = ? ORDER BY id DESC LIMIT 5", (match_id,))
    events = events_cur.fetchall()
    
    # Active Window
    window_cur = db.execute("SELECT * FROM prediction_windows WHERE match_id = ? AND status IN ('OPEN', 'CLOSED') ORDER BY id DESC LIMIT 1", (match_id,))
    active_window = window_cur.fetchone()
    
    # Has user predicted on active window?
    user_prediction = None
    if active_window:
        pred_cur = db.execute("SELECT * FROM predictions WHERE window_id = ? AND user_id = ?", (active_window['id'], session['user_id']))
        user_prediction = pred_cur.fetchone()
        
    # Resolved Windows (history)
    resolved_cur = db.execute("""
        SELECT w.*, p.selected_option, p.points_earned
        FROM prediction_windows w
        LEFT JOIN predictions p ON w.id = p.window_id AND p.user_id = ?
        WHERE w.match_id = ? AND w.status = 'RESOLVED'
        ORDER BY w.id DESC LIMIT 5
    """, (session['user_id'], match_id))
    resolved_windows = resolved_cur.fetchall()
        
    return render_template('match.html', 
                          match=match, 
                          events=events, 
                          active_window=active_window, 
                          user_prediction=user_prediction,
                          resolved_windows=resolved_windows)

@app.route('/predict/<int:window_id>', methods=['POST'])
@login_required
def predict(window_id):
    # In-Memory Rate Limiting
    ip = request.remote_addr
    now = time.time()
    if ip not in RATE_LIMITS:
        RATE_LIMITS[ip] = []
    # Filter out old requests
    RATE_LIMITS[ip] = [t for t in RATE_LIMITS[ip] if now - t < RATE_LIMIT_WINDOW_SEC]
    if len(RATE_LIMITS[ip]) >= RATE_LIMIT_MAX_REQUESTS:
        abort(429, "Too many requests. Please slow down.")
    RATE_LIMITS[ip].append(now)

    option = request.form.get('option')
    if option not in ['A', 'B', 'C', 'D']:
        flash("Invalid option selected.", "error")
        return redirect(request.referrer or url_for('index'))
        
    user_id = session['user_id']
    db = get_db()
    
    # Verify window is OPEN and within valid time bounds
    window_cur = db.execute("SELECT match_id, status, opened_at FROM prediction_windows WHERE id = ?", (window_id,))
    window = window_cur.fetchone()
    
    if not window or window['status'] != 'OPEN':
        flash("This prediction window is closed or no longer valid.", "error")
        return redirect(url_for('match_view', match_id=window['match_id'] if window else 1))
        
    opened_at = datetime.strptime(window['opened_at'], '%Y-%m-%d %H:%M:%S')
    if (datetime.utcnow() - opened_at).total_seconds() > 30:
        flash("This prediction window has timed out.", "error")
        return redirect(url_for('match_view', match_id=window['match_id']))
        
    # Verify tokens and deduct
    user_cur = db.execute("SELECT tokens FROM users WHERE id = ?", (user_id,))
    user = user_cur.fetchone()
    if user['tokens'] < 2:
        flash("Not enough tokens to predict!", "error")
        return redirect(url_for('match_view', match_id=window['match_id']))
        
    try:
        # Subtract tokens
        db.execute("UPDATE users SET tokens = tokens - 2 WHERE id = ?", (user_id,))
        # Record prediction
        db.execute("INSERT INTO predictions (user_id, window_id, selected_option) VALUES (?, ?, ?)", (user_id, window_id, option))
        db.commit()
        flash("Prediction submitted! (-2 tokens)", "success")
    except sqlite3.IntegrityError:
        db.rollback()
        flash("You have already submitted a prediction for this window.", "error")
        
    return redirect(url_for('match_view', match_id=window['match_id']))

@app.route('/leaderboard')
def leaderboard():
    db = get_db()
    
    # Check if a specific match is requested via ?match_id=
    match_id = request.args.get('match_id', type=int)
    
    if match_id:
        # Match-specific leaderboard: Join predictions explicitly filtered by match
        cur = db.execute("""
            SELECT u.username, 
                   SUM(p.points_earned) as total_match_points, 
                   u.streak as current_streak
            FROM users u
            JOIN predictions p ON u.id = p.user_id
            JOIN prediction_windows w ON p.window_id = w.id
            WHERE w.match_id = ?
            GROUP BY u.id
            ORDER BY total_match_points DESC 
            LIMIT 20
        """, (match_id,))
        leaders = cur.fetchall()
        
        # Get match title
        m_cur = db.execute("SELECT title FROM matches WHERE id = ?", (match_id,))
        match = m_cur.fetchone()
        match_title = match['title'] if match else "Unknown Match"
    else:
        # Global leaderboard (tie breaker logic: we don't have updated_at yet in this MVP users table, so fallback to streak)
        cur = db.execute("SELECT username, points, streak FROM users ORDER BY points DESC, streak DESC LIMIT 50")
        leaders = cur.fetchall()
        match_title = None

    # Fetch active matches for the dropdown/tab navigation
    matches_cur = db.execute("SELECT id, title FROM matches ORDER BY status ASC, id DESC")
    available_matches = matches_cur.fetchall()
        
    return render_template('leaderboard.html', 
                          leaders=leaders, 
                          is_match_specific=bool(match_id),
                          match_title=match_title,
                          current_match_id=match_id,
                          available_matches=available_matches)

if __name__ == '__main__':
    app.run(debug=True, use_reloader=False) # Important: Disable reloader so background thread doesn't fire twice
