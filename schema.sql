DROP TABLE IF EXISTS predictions;
DROP TABLE IF EXISTS prediction_windows;
DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS matches;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 100,
    points INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'SCHEDULED', -- SCHEDULED, LIVE, FINISHED
    match_minute INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL,
    event_type TEXT NOT NULL, -- CORNER, SHOT, FOUL, GOAL, YELLOW_CARD, RED_CARD
    minute INTEGER NOT NULL,
    description TEXT NOT NULL,
    FOREIGN KEY (match_id) REFERENCES matches (id)
);

CREATE TABLE prediction_windows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL,
    question TEXT NOT NULL,
    option_a TEXT NOT NULL,
    option_b TEXT NOT NULL,
    option_c TEXT NOT NULL,
    option_d TEXT NOT NULL,
    correct_option TEXT, -- 'A', 'B', 'C', 'D'
    status TEXT NOT NULL DEFAULT 'OPEN', -- OPEN, CLOSED, RESOLVED
    opened_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    closed_at TIMESTAMP,
    FOREIGN KEY (match_id) REFERENCES matches (id)
);

CREATE TABLE predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    window_id INTEGER NOT NULL,
    selected_option TEXT NOT NULL, -- 'A', 'B', 'C', 'D'
    points_earned INTEGER DEFAULT 0,
    processed BOOLEAN NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (window_id) REFERENCES prediction_windows (id),
    UNIQUE(user_id, window_id) -- Prevent duplicate submissions
);

-- Insert a sample match
INSERT INTO matches (title, status, match_minute) VALUES ('North London Derby: Arsenal vs Tottenham', 'LIVE', 1);
INSERT INTO matches (title, status, match_minute) VALUES ('El Clasico: Real Madrid vs Barcelona', 'SCHEDULED', 0);
