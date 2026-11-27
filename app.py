import hmac
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import requests
from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask, Response, jsonify, redirect, render_template, request, send_from_directory, url_for
from pypdf import PdfReader
from docx import Document

BASE = Path(__file__).parent
UPLOADS = BASE / "uploads"
UPLOADS.mkdir(exist_ok=True)
DB = BASE / "jobpilot.db"
TARGET_ROLES = ("devops engineer", "senior devops engineer", "platform engineer", "devops manager", "integration engineer", "integration manager")
RESUMES = {"engineer": BASE / "resumes" / "engineer-level" / "Srdevops2026karthik.pdf", "manager": BASE / "resumes" / "manager-level" / "manager-kaerthikres-2026.docx"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024


@app.before_request
def require_authentication():
    if request.endpoint == "static":
        return None

    username = os.environ.get("APP_USERNAME")
    password = os.environ.get("APP_PASSWORD")
    if not username or not password:
        app.logger.error("APP_USERNAME and APP_PASSWORD must be configured")
        return "Authentication is not configured. Set APP_USERNAME and APP_PASSWORD.", 503

    auth = request.authorization
    if (
        not auth
        or auth.type.lower() != "basic"
        or auth.username is None
        or auth.password is None
        or not hmac.compare_digest(auth.username.encode("utf-8"), username.encode("utf-8"))
        or not hmac.compare_digest(auth.password.encode("utf-8"), password.encode("utf-8"))
    ):
        return Response(
            "Authentication required.",
            401,
            {"WWW-Authenticate": 'Basic realm="JobPilot"'},
        )

    return None


def conn():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    with conn() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY CHECK (id=1), name TEXT, email TEXT, resume_file TEXT, resume_text TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, title TEXT, company TEXT, location TEXT, description TEXT, url TEXT, tags TEXT, posted_at TEXT, score INTEGER DEFAULT 0, saved_at TEXT);
        CREATE TABLE IF NOT EXISTS applications (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT UNIQUE, status TEXT, applied_at TEXT, notes TEXT);
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        """)


def get_profile():
    with conn() as db:
        row = db.execute("SELECT * FROM profile WHERE id=1").fetchone()
    return dict(row) if row else {"name": "", "email": "", "resume_text": "", "resume_file": ""}


def keywords(text):
    common = {"and", "the", "with", "for", "from", "that", "this", "your", "are", "you", "our", "will", "have", "using", "work", "job", "years", "experience", "skills"}
    return {x.lower() for x in re.findall(r"[A-Za-z][A-Za-z+#.]{2,}", text) if x.lower() not in common}


def score_job(description, resume):
    resume_words = keywords(resume)
    job_words = keywords(description)
    if not resume_words or not job_words:
        return 0
    return min(100, round(100 * len(resume_words & job_words) / max(1, min(len(job_words), 35))))


def resume_text(level):
    path = RESUMES.get(level)
    if not path or not path.is_file():
        return ""
    try:
        if path.suffix.lower() == ".pdf":
            return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        return "\n".join(p.text for p in Document(path).paragraphs)
    except Exception:
        return ""


def fetch_jobs(query=""):
    """Pull open, public listings from Remotive. Gracefully falls back to no new jobs offline."""
    try:
        data = requests.get("https://remotive.com/api/remote-jobs", params={"search": query}, timeout=12).json()
        return data.get("jobs", [])
    except (requests.RequestException, ValueError):
        return []


def refresh_jobs(query=""):
    profile = get_profile()
    resumes = {level: resume_text(level) for level in RESUMES}
    now = datetime.now(timezone.utc).isoformat()
    jobs_by_id = {}
    for term in ([query] if query else TARGET_ROLES):
        for item in fetch_jobs(term):
            jobs_by_id[str(item.get("id"))] = item
    jobs = list(jobs_by_id.values())
    with conn() as db:
        for item in jobs:
            description = re.sub("<[^>]+>", " ", item.get("description", ""))
            db.execute("""INSERT INTO jobs(id,title,company,location,description,url,tags,posted_at,score,saved_at)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET score=excluded.score, saved_at=excluded.saved_at""", (
                str(item.get("id")), item.get("title", "Untitled"), item.get("company_name", "Unknown"),
                item.get("candidate_required_location", "Remote"), description, item.get("url", ""),
                json.dumps(item.get("tags", [])), item.get("publication_date", ""), score_job(description, resumes["manager" if re.search(r"\b(manager|management|director|head)\b", item.get("title", ""), re.I) else "engineer"] or profile.get("resume_text", "")), now))
        db.execute("INSERT INTO settings(key,value) VALUES('last_refresh',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now,))
    return len(jobs)


def scheduled_refresh():
    refresh_jobs()


@app.route("/")
def index():
    with conn() as db:
        jobs = [dict(r) for r in db.execute("""SELECT j.*, a.status application_status FROM jobs j LEFT JOIN applications a ON a.job_id=j.id
            ORDER BY j.score DESC, j.posted_at DESC LIMIT 100""").fetchall()]
        setting = db.execute("SELECT value FROM settings WHERE key='last_refresh'").fetchone()
    for job in jobs:
        job["tags"] = json.loads(job["tags"] or "[]")[:5]
    return render_template("index.html", jobs=jobs, profile=get_profile(), last_refresh=setting["value"] if setting else None)


@app.post("/profile")
def save_profile():
    name, email = request.form.get("name", ""), request.form.get("email", "")
    existing = get_profile()
    resume_text, resume_file = existing.get("resume_text", ""), existing.get("resume_file", "")
    file = request.files.get("resume")
    if file and file.filename:
        safe = f"{uuid4().hex}_{Path(file.filename).name}"
        path = UPLOADS / safe
        file.save(path)
        resume_file = safe
        if path.suffix.lower() == ".pdf":
            try: resume_text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
            except Exception: resume_text = ""
        else:
            resume_text = path.read_text(errors="ignore")
    with conn() as db:
        db.execute("INSERT INTO profile(id,name,email,resume_file,resume_text,updated_at) VALUES(1,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,email=excluded.email,resume_file=excluded.resume_file,resume_text=excluded.resume_text,updated_at=excluded.updated_at", (name, email, resume_file, resume_text, datetime.now(timezone.utc).isoformat()))
    return redirect(url_for("index"))


@app.post("/search")
def search():
    query = request.form.get("query", "").strip()
    with conn() as db: db.execute("INSERT INTO settings(key,value) VALUES('query',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (query,))
    count = refresh_jobs(query)
    return jsonify({"ok": True, "count": count, "message": f"Found {count} current public listings."})


@app.post("/jobs/<job_id>/apply")
def apply(job_id):
    """Records an approved application; browser navigation stays user-controlled."""
    with conn() as db:
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job: return jsonify({"ok": False, "error": "Job not found"}), 404
        db.execute("INSERT INTO applications(job_id,status,applied_at,notes) VALUES(?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET status=excluded.status, applied_at=excluded.applied_at", (job_id, "Ready to submit", datetime.now(timezone.utc).isoformat(), "Review the employer form and submit yourself."))
    return jsonify({"ok": True, "url": job["url"]})


@app.get("/resume/<path:name>")
def resume(name):
    return send_from_directory(UPLOADS, name, as_attachment=True)


@app.get("/resumes/<level>")
def selected_resume(level):
    path = RESUMES.get(level)
    if not path or not path.is_file():
        return "Resume not found", 404
    return send_from_directory(path.parent, path.name, as_attachment=True)


init_db()
scheduler = BackgroundScheduler(daemon=True, timezone="UTC")
scheduler.add_job(scheduled_refresh, "interval", hours=2, id="job-refresh", replace_existing=True)
scheduler.start()

if __name__ == "__main__":
    app.run(debug=False, port=5000)
