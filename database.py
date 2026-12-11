import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "donorg.db"

def connect():
    DB_PATH.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

async def init_db():
    with connect() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            app_no TEXT UNIQUE,
            user_id INTEGER NOT NULL,
            username TEXT,
            name TEXT NOT NULL,
            age INTEGER NOT NULL,
            city TEXT NOT NULL,
            district TEXT,
            other_city TEXT,
            directions TEXT NOT NULL,
            experience TEXT,
            motivation TEXT,
            status TEXT NOT NULL DEFAULT 'new',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """)
        con.execute("""
        CREATE TABLE IF NOT EXISTS admin_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            application_id INTEGER NOT NULL,
            UNIQUE(admin_id, message_id)
        )
        """)

def create_application(**kwargs):
    with connect() as con:
        cur = con.execute("""
        INSERT INTO applications
        (user_id, username, name, age, city, district, other_city, directions, experience, motivation)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            kwargs["user_id"], kwargs["username"], kwargs["name"], kwargs["age"],
            kwargs["city"], kwargs["district"], kwargs["other_city"], kwargs["directions"],
            kwargs["experience"], kwargs["motivation"]
        ))
        app_id = cur.lastrowid
        app_no = f"DO-{app_id:04d}"
        con.execute("UPDATE applications SET app_no=? WHERE id=?", (app_no, app_id))
        return app_no, app_id

def _dict(row):
    return dict(row) if row else None

def get_application(app_id=None, app_no=None, user_id=None):
    with connect() as con:
        if app_id is not None:
            row = con.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
        elif app_no is not None:
            row = con.execute("SELECT * FROM applications WHERE app_no=?", (app_no,)).fetchone()
        elif user_id is not None:
            row = con.execute("SELECT * FROM applications WHERE user_id=? ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        else:
            return None
        return _dict(row)

def list_applications(limit=20, services=None):
    with connect() as con:
        rows = con.execute("SELECT * FROM applications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        result = [_dict(r) for r in rows]
        if services is None:
            return result
        return [r for r in result if set(r["directions"].split(", ")).intersection(set(services))]

def update_status(app_id, status):
    with connect() as con:
        con.execute("UPDATE applications SET status=? WHERE id=?", (status, app_id))

def save_admin_message(admin_id, message_id, app_id):
    with connect() as con:
        con.execute(
            "INSERT OR IGNORE INTO admin_messages(admin_id, message_id, application_id) VALUES (?, ?, ?)",
            (admin_id, message_id, app_id)
        )

def find_applicant_by_admin_message(admin_id, message_id):
    with connect() as con:
        row = con.execute("""
        SELECT a.* FROM applications a
        JOIN admin_messages m ON m.application_id=a.id
        WHERE m.admin_id=? AND m.message_id=?
        """, (admin_id, message_id)).fetchone()
        return _dict(row)
