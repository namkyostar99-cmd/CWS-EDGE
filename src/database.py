import sqlite3

def init_db():
    conn = sqlite3.connect('cws_data.db')
    cur = conn.cursor()
    # 1. ROI 설정 저장 테이블 (스트리밍 URL별로 저장)
    cur.execute('''CREATE TABLE IF NOT EXISTS roi_settings (
                    stream_url TEXT PRIMARY KEY,
                    points TEXT)''')
    # 2. 위반 기록 저장 테이블
    cur.execute('''CREATE TABLE IF NOT EXISTS violation_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME,
                    obj_id INTEGER,
                    image_path TEXT,
                    stream_url TEXT)''')
    conn.commit()
    conn.close()

def save_roi_db(url, points_str):
    conn = sqlite3.connect('cws_data.db')
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO roi_settings VALUES (?, ?)", (url, points_str))
    conn.commit()
    conn.close()

def get_roi_db(url):
    conn = sqlite3.connect('cws_data.db')
    cur = conn.cursor()
    cur.execute("SELECT points FROM roi_settings WHERE stream_url = ?", (url,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None

def add_violation_db(obj_id, img_path, url):
    conn = sqlite3.connect('cws_data.db')
    cur = conn.cursor()
    cur.execute("INSERT INTO violation_logs (timestamp, obj_id, image_path, stream_url) VALUES (DATETIME('now','localtime'), ?, ?, ?)",
                (obj_id, img_path, url))
    conn.commit()
    last_id = cur.lastrowid
    conn.close()
    return last_id