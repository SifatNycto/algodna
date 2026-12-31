from io import BytesIO
import hmac
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import urlparse

from flask import Flask, abort, flash, redirect, render_template, request, send_file, session, url_for
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "algodna.db")

TOPICS = [
    "Arrays", "Strings", "Implementation", "Sorting", "Searching", "Two Pointers",
    "Binary Search", "Recursion", "Backtracking", "Greedy", "Brute Force",
    "Dynamic Programming", "Graphs", "Trees", "Number Theory",
    "Bit Manipulation", "Data Structures", "Other",
]
DIFFICULTIES = ["Beginner", "Easy", "Medium", "Hard"]
RESULTS = ["Solved", "Attempted"]
MIN_PRACTICE_DATE = date(2000, 1, 1)
MAX_AVATAR_BYTES = 2 * 1024 * 1024
MAX_AVATAR_PIXELS = 20_000_000
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
AVATAR_MIME_TYPES = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")
app.config["SESSION_PERMANENT"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = MAX_AVATAR_BYTES + 128 * 1024


def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def db_connection():
    connection = get_db()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def parse_topic_string(value):
    if not value:
        return []
    seen = set()
    parsed = []
    for part in value.split(","):
        item = part.strip()
        if item and item not in seen:
            seen.add(item)
            parsed.append(item)
    return parsed


def init_db():
    with db_connection() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        user_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()
        }
        profile_columns = {
            "full_name": "TEXT NOT NULL DEFAULT ''",
            "bio": "TEXT NOT NULL DEFAULT ''",
            "location": "TEXT NOT NULL DEFAULT ''",
            "website": "TEXT NOT NULL DEFAULT ''",
            "avatar_data": "BLOB",
            "avatar_mime": "TEXT",
        }
        for column, definition in profile_columns.items():
            if column not in user_columns:
                db.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
        db.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_nocase
            ON users(username COLLATE NOCASE)
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                problem_name TEXT NOT NULL,
                platform TEXT NOT NULL,
                topic TEXT NOT NULL,
                difficulty TEXT NOT NULL CHECK (difficulty IN ('Beginner', 'Easy', 'Medium', 'Hard')),
                result TEXT NOT NULL CHECK (result IN ('Solved', 'Attempted')),
                attempts_count INTEGER NOT NULL CHECK (attempts_count >= 1),
                wrong_attempts INTEGER NOT NULL CHECK (wrong_attempts >= 0),
                notes TEXT NOT NULL DEFAULT '',
                solved_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS attempt_topics (
                attempt_id INTEGER NOT NULL,
                topic TEXT NOT NULL,
                PRIMARY KEY (attempt_id, topic),
                FOREIGN KEY (attempt_id) REFERENCES attempts(id) ON DELETE CASCADE
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_attempts_user ON attempts(user_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_attempts_topic ON attempts(user_id, topic)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_attempts_date ON attempts(user_id, solved_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_attempt_topics_topic ON attempt_topics(topic)")

        # Idempotently backfill join table for any pre-existing single-topic rows.
        missing = db.execute("""
            SELECT a.id, a.topic
            FROM attempts a
            LEFT JOIN attempt_topics at ON at.attempt_id = a.id
            WHERE at.attempt_id IS NULL
        """).fetchall()
        for row in missing:
            for item in parse_topic_string(row["topic"]):
                db.execute(
                    "INSERT OR IGNORE INTO attempt_topics (attempt_id, topic) VALUES (?, ?)",
                    (row["id"], item),
                )


init_db()


def is_safe_redirect(target):
    if not target:
        return False
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc:
        return parsed.netloc == request.host and parsed.scheme in ("http", "https")
    return target.startswith("/") and not target.startswith("//")


def user_exists(user_id):
    if user_id is None:
        return False
    with db_connection() as db:
        row = db.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone()
    return row is not None


def get_user_profile(user_id):
    with db_connection() as db:
        row = db.execute("""
            SELECT id, username, full_name, bio, location, website, created_at,
                   avatar_mime IS NOT NULL AS has_avatar
            FROM users WHERE id = ?
        """, (user_id,)).fetchone()
    return dict(row) if row else None


def login_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        user_id = session.get("user_id")
        profile = get_user_profile(user_id) if user_id is not None else None
        if profile is None:
            session.clear()
            return redirect(url_for("login"))
        session["username"] = profile["username"]
        session["display_name"] = profile["full_name"]
        session["has_avatar"] = bool(profile["has_avatar"])
        return view(**kwargs)
    return wrapped_view


def current_user_id():
    return session.get("user_id")


def fetch_attempts(user_id):
    with db_connection() as db:
        rows = db.execute(
            "SELECT * FROM attempts WHERE user_id = ? ORDER BY solved_at DESC, id DESC",
            (user_id,),
        ).fetchall()
        topic_rows = db.execute("""
            SELECT at.attempt_id, at.topic
            FROM attempt_topics at
            INNER JOIN attempts a ON a.id = at.attempt_id
            WHERE a.user_id = ?
        """, (user_id,)).fetchall()

    topics_by_attempt = {}
    for tr in topic_rows:
        topics_by_attempt.setdefault(tr["attempt_id"], []).append(tr["topic"])

    topic_rank = {name: idx for idx, name in enumerate(TOPICS)}
    result = []
    for row in rows:
        item = dict(row)
        linked = topics_by_attempt.get(item["id"])
        if linked:
            item["topics"] = sorted(linked, key=lambda name: (topic_rank.get(name, 999), name))
        else:
            item["topics"] = parse_topic_string(item["topic"])
        result.append(item)
    return result


def build_analytics(rows):
    total = len(rows)
    solved = sum(1 for row in rows if row["result"] == "Solved")
    attempted = total - solved
    wrong = sum(row["wrong_attempts"] for row in rows)
    success_rate = round((solved / total) * 100) if total else 0

    topic_stats = {}
    difficulty_stats = {}
    topic_mentions = 0
    for row in rows:
        row_topics = row.get("topics") or parse_topic_string(row["topic"])
        for topic in row_topics:
            topic_mentions += 1
            topic_stats.setdefault(topic, {"total": 0, "solved": 0, "wrong": 0})
            topic_stats[topic]["total"] += 1
            topic_stats[topic]["solved"] += row["result"] == "Solved"
            topic_stats[topic]["wrong"] += row["wrong_attempts"]

        level = row["difficulty"]
        difficulty_stats.setdefault(level, {"total": 0, "solved": 0})
        difficulty_stats[level]["total"] += 1
        difficulty_stats[level]["solved"] += row["result"] == "Solved"

    topics = []
    for name, data in topic_stats.items():
        rate = round(data["solved"] / data["total"] * 100)
        struggle = min(100, round((100 - rate) * 0.7 + min(data["wrong"] * 5, 30)))
        topics.append({
            "name": name, "total": data["total"], "solved": data["solved"],
            "rate": rate, "wrong": data["wrong"], "struggle": struggle,
        })
    topics.sort(key=lambda item: (item["struggle"], item["total"]), reverse=True)

    difficulty = []
    for level in DIFFICULTIES:
        data = difficulty_stats.get(level, {"total": 0, "solved": 0})
        rate = round(data["solved"] / data["total"] * 100) if data["total"] else 0
        difficulty.append({"name": level, "total": data["total"], "rate": rate})

    dates = {row["solved_at"] for row in rows}
    today = date.today()
    active_days = 0
    for offset in range(365):
        day = (today - timedelta(days=offset)).isoformat()
        if day in dates:
            active_days += 1
        elif offset > 0:
            break

    return {
        "total": total, "solved": solved, "attempted": attempted,
        "wrong": wrong, "success_rate": success_rate,
        "topics": topics, "difficulty": difficulty,
        "active_days": active_days, "topic_mentions": topic_mentions,
    }


def default_log_form():
    today_iso = date.today().isoformat()
    return {
        "problem_name": "",
        "platform": "",
        "topics": [],
        "difficulty": "",
        "result": "Solved",
        "attempts_count": "1",
        "wrong_attempts": "0",
        "solved_at": today_iso,
        "notes": "",
    }


def parse_selected_topics(form):
    raw_list = form.getlist("topics")
    if not raw_list:
        single = form.get("topic", "").strip()
        if single:
            raw_list = parse_topic_string(single)
    seen = set()
    cleaned = []
    invalid = []
    for item in raw_list:
        name = item.strip()
        if not name:
            continue
        if name not in TOPICS:
            invalid.append(name)
        elif name not in seen:
            seen.add(name)
            cleaned.append(name)
    return cleaned, invalid


@app.route("/")
@login_required
def index():
    rows = fetch_attempts(current_user_id())
    analytics = build_analytics(rows)
    recent = rows[:6]
    priority_topics = analytics["topics"][:3]
    return render_template(
        "dashboard.html",
        analytics=analytics,
        recent=recent,
        priority_topics=priority_topics,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET" and user_exists(session.get("user_id")):
        return redirect(url_for("index"))

    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirmation = request.form.get("confirmation", "")

        if not username or not password or not confirmation:
            flash("Please complete every field.", "danger")
            return render_template("register.html", username=username)
        if len(username) < 3 or len(username) > 32:
            flash("Username must contain between 3 and 32 characters.", "danger")
            return render_template("register.html", username=username)
        if password != confirmation:
            flash("Passwords do not match.", "danger")
            return render_template("register.html", username=username)
        if len(password) < 6:
            flash("Use a password with at least 6 characters.", "danger")
            return render_template("register.html", username=username)

        try:
            with db_connection() as db:
                existing = db.execute(
                    "SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (username,)
                ).fetchone()
                if existing:
                    flash("That username is already taken.", "danger")
                    return render_template("register.html", username=username)
                cursor = db.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                session.clear()
                session["user_id"] = cursor.lastrowid
                session["username"] = username
                session["display_name"] = ""
                session["has_avatar"] = False
            flash("Your ALGO DNA profile has been created.", "success")
            return redirect(url_for("index"))
        except sqlite3.IntegrityError:
            flash("That username is already taken.", "danger")

    return render_template("register.html", username=username)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and user_exists(session.get("user_id")):
        return redirect(url_for("index"))

    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or not password:
            flash("Enter your username and password.", "danger")
            return render_template("login.html", username=username)

        with db_connection() as db:
            user = db.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "danger")
            return render_template("login.html", username=username)

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["display_name"] = user["full_name"]
        session["has_avatar"] = bool(user["avatar_mime"])
        flash("Welcome back. Let's inspect your problem-solving patterns.", "success")
        return redirect(url_for("index"))

    return render_template("login.html", username=username)


@app.route("/profile")
@login_required
def profile():
    profile_data = get_user_profile(current_user_id())
    return render_template("profile.html", profile=profile_data, editing=False)


@app.route("/profile/edit", methods=["GET", "POST"])
@login_required
def edit_profile():
    profile_data = get_user_profile(current_user_id())
    csrf_token = session.get("profile_csrf_token")
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        session["profile_csrf_token"] = csrf_token
    form_data = {
        "full_name": profile_data["full_name"],
        "username": profile_data["username"],
        "bio": profile_data["bio"],
        "location": profile_data["location"],
        "website": profile_data["website"],
    }

    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        if not hmac.compare_digest(csrf_token, submitted_token):
            flash("Your edit session expired. Reload the page and try again.", "danger")
            return redirect(url_for("edit_profile"))

        form_data = {
            "full_name": request.form.get("full_name", "").strip(),
            "username": request.form.get("username", "").strip(),
            "bio": request.form.get("bio", "").strip(),
            "location": request.form.get("location", "").strip(),
            "website": request.form.get("website", "").strip(),
        }
        avatar_file = request.files.get("avatar")
        avatar_data = None
        avatar_mime = None
        has_new_avatar = bool(avatar_file and avatar_file.filename)
        errors = []

        if not USERNAME_PATTERN.fullmatch(form_data["username"]):
            errors.append("Username must be 3–32 characters using only letters, numbers, underscores, or hyphens.")
        if len(form_data["full_name"]) > 80:
            errors.append("Full name must be 80 characters or fewer.")
        if len(form_data["bio"]) > 300:
            errors.append("Bio must be 300 characters or fewer.")
        if len(form_data["location"]) > 80:
            errors.append("Location must be 80 characters or fewer.")
        if len(form_data["website"]) > 200:
            errors.append("Website must be 200 characters or fewer.")

        if form_data["website"]:
            parsed_website = urlparse(form_data["website"])
            if parsed_website.scheme not in ("http", "https") or not parsed_website.netloc:
                errors.append("Website must be a complete http:// or https:// URL.")

        with db_connection() as db:
            username_taken = db.execute("""
                SELECT 1 FROM users
                WHERE LOWER(username) = LOWER(?) AND id != ?
            """, (form_data["username"], current_user_id())).fetchone()

        if username_taken:
            errors.append("That username is already taken.")

        if has_new_avatar:
            uploaded_data = avatar_file.stream.read(MAX_AVATAR_BYTES + 1)
            if len(uploaded_data) > MAX_AVATAR_BYTES:
                errors.append("Profile pictures must be 2 MB or smaller.")
            else:
                try:
                    image = Image.open(BytesIO(uploaded_data))
                    image_format = image.format
                    if image.width * image.height > MAX_AVATAR_PIXELS:
                        errors.append("Profile picture dimensions are too large.")
                    elif image_format not in AVATAR_MIME_TYPES:
                        errors.append("Use a PNG, JPEG, GIF, or WebP profile picture.")
                    else:
                        image.verify()
                        avatar_data = uploaded_data
                        avatar_mime = AVATAR_MIME_TYPES[image_format]
                except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
                    errors.append("The uploaded profile picture is not a valid supported image.")

        if errors:
            for error in errors:
                flash(error, "danger")
            return render_template(
                "profile.html", profile=profile_data, form_data=form_data,
                editing=True, csrf_token=csrf_token,
            )

        remove_avatar = request.form.get("remove_avatar") == "1" and not has_new_avatar
        try:
            with db_connection() as db:
                if has_new_avatar:
                    db.execute("""
                        UPDATE users
                        SET username = ?, full_name = ?, bio = ?, location = ?, website = ?,
                            avatar_data = ?, avatar_mime = ?
                        WHERE id = ?
                    """, (
                        form_data["username"], form_data["full_name"], form_data["bio"],
                        form_data["location"], form_data["website"], avatar_data, avatar_mime,
                        current_user_id(),
                    ))
                elif remove_avatar:
                    db.execute("""
                        UPDATE users
                        SET username = ?, full_name = ?, bio = ?, location = ?, website = ?,
                            avatar_data = NULL, avatar_mime = NULL
                        WHERE id = ?
                    """, (
                        form_data["username"], form_data["full_name"], form_data["bio"],
                        form_data["location"], form_data["website"], current_user_id(),
                    ))
                else:
                    db.execute("""
                        UPDATE users
                        SET username = ?, full_name = ?, bio = ?, location = ?, website = ?
                        WHERE id = ?
                    """, (
                        form_data["username"], form_data["full_name"], form_data["bio"],
                        form_data["location"], form_data["website"], current_user_id(),
                    ))
        except sqlite3.IntegrityError:
            flash("That username is already taken.", "danger")
            return render_template(
                "profile.html", profile=profile_data, form_data=form_data,
                editing=True, csrf_token=csrf_token,
            )
        except sqlite3.DatabaseError:
            app.logger.exception("Unable to update profile for user %s", current_user_id())
            flash("We could not save your profile. Please try again.", "danger")
            return render_template(
                "profile.html", profile=profile_data, form_data=form_data,
                editing=True, csrf_token=csrf_token,
            )

        session["username"] = form_data["username"]
        session["display_name"] = form_data["full_name"]
        session["has_avatar"] = has_new_avatar or (bool(profile_data["has_avatar"]) and not remove_avatar)
        flash("Your profile has been updated.", "success")
        return redirect(url_for("profile"))

    return render_template(
        "profile.html", profile=profile_data, form_data=form_data,
        editing=True, csrf_token=csrf_token,
    )


@app.route("/profile/avatar")
@login_required
def profile_avatar():
    with db_connection() as db:
        avatar = db.execute(
            "SELECT avatar_data, avatar_mime FROM users WHERE id = ?",
            (current_user_id(),),
        ).fetchone()
    if not avatar or not avatar["avatar_data"] or avatar["avatar_mime"] not in AVATAR_MIME_TYPES.values():
        abort(404)
    response = send_file(
        BytesIO(avatar["avatar_data"]),
        mimetype=avatar["avatar_mime"],
        max_age=0,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/log", methods=["GET", "POST"])
@login_required
def log_attempt():
    today_date = date.today()
    today_iso = today_date.isoformat()
    yesterday_iso = (today_date - timedelta(days=1)).isoformat()
    form_data = default_log_form()

    def render_log():
        return render_template(
            "log.html",
            topics=TOPICS,
            difficulties=DIFFICULTIES,
            today=today_iso,
            yesterday=yesterday_iso,
            min_date=MIN_PRACTICE_DATE.isoformat(),
            form_data=form_data,
        )

    if request.method == "POST":
        problem = request.form.get("problem_name", "").strip()
        platform = request.form.get("platform", "").strip()
        selected_topics, invalid_topics = parse_selected_topics(request.form)
        difficulty = request.form.get("difficulty", "").strip()
        result = request.form.get("result", "").strip()
        notes = request.form.get("notes", "").strip()
        solved_at_value = request.form.get("solved_at", "").strip()
        attempts_raw = request.form.get("attempts_count", "").strip()
        wrong_raw = request.form.get("wrong_attempts", "").strip()

        form_data = {
            "problem_name": problem,
            "platform": platform,
            "topics": selected_topics,
            "difficulty": difficulty,
            "result": result or "Solved",
            "attempts_count": attempts_raw,
            "wrong_attempts": wrong_raw,
            "solved_at": solved_at_value,
            "notes": notes,
        }

        if invalid_topics:
            flash("Please select only valid algorithm topics.", "danger")
            return render_log()

        if not all([problem, platform, difficulty, result, solved_at_value, attempts_raw, wrong_raw]) or not selected_topics:
            flash("Please complete all required fields and select at least one topic.", "danger")
            return render_log()

        if len(problem) > 160:
            flash("Problem name must be 160 characters or fewer.", "danger")
            return render_log()

        if len(platform) > 80:
            flash("Platform name must be 80 characters or fewer.", "danger")
            return render_log()

        if len(notes) > 2000:
            flash("Notes must be 2000 characters or fewer.", "danger")
            return render_log()

        try:
            attempts_count = int(attempts_raw)
            wrong_attempts = int(wrong_raw)
        except ValueError:
            flash("Attempts and wrong attempts must be whole numbers.", "danger")
            return render_log()

        try:
            solved_at = datetime.strptime(solved_at_value, "%Y-%m-%d").date()
            if solved_at > today_date or solved_at < MIN_PRACTICE_DATE:
                flash(
                    f"Please enter a valid practice date between {MIN_PRACTICE_DATE.isoformat()} and {today_iso}.",
                    "danger",
                )
                return render_log()
        except ValueError:
            flash("Please enter a valid practice date (YYYY-MM-DD).", "danger")
            return render_log()

        if difficulty not in DIFFICULTIES:
            flash("Choose a valid difficulty.", "danger")
            return render_log()

        if result not in RESULTS:
            flash("Choose a valid result.", "danger")
            return render_log()

        if attempts_count < 1 or attempts_count > 10000:
            flash("Total attempts must be between 1 and 10000.", "danger")
            return render_log()

        if wrong_attempts < 0 or wrong_attempts > attempts_count:
            flash("Wrong attempts must be between 0 and total attempts.", "danger")
            return render_log()

        if result == "Solved" and wrong_attempts >= attempts_count:
            flash("For a solved problem, wrong attempts must be less than total attempts.", "danger")
            return render_log()

        topic_display = ", ".join(selected_topics)
        try:
            with db_connection() as db:
                cursor = db.execute("""
                    INSERT INTO attempts
                    (user_id, problem_name, platform, topic, difficulty, result,
                     attempts_count, wrong_attempts, notes, solved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    current_user_id(), problem, platform, topic_display, difficulty,
                    result, attempts_count, wrong_attempts, notes, solved_at.isoformat(),
                ))
                attempt_id = cursor.lastrowid
                db.executemany(
                    "INSERT OR IGNORE INTO attempt_topics (attempt_id, topic) VALUES (?, ?)",
                    [(attempt_id, name) for name in selected_topics],
                )
            flash("Problem added to your learning DNA.", "success")
            return redirect(url_for("index"))
        except sqlite3.DatabaseError:
            flash("We could not save this practice record. Please try again.", "danger")

    return render_log()


@app.route("/insights")
@login_required
def insights():
    rows = fetch_attempts(current_user_id())
    analytics = build_analytics(rows)
    return render_template("insights.html", analytics=analytics, attempts=rows)


@app.route("/roadmap")
@login_required
def roadmap():
    analytics = build_analytics(fetch_attempts(current_user_id()))
    if not analytics["topics"]:
        plan = []
        intro = "Log a few practice sessions first. ALGO DNA needs your activity to identify your strongest and weakest topics."
    else:
        plan = []
        for topic in analytics["topics"][:5]:
            if topic["total"] < 2:
                action = "Build a foundation: solve 3 beginner or easy problems and write down the key idea."
            elif topic["rate"] < 50:
                action = "Revisit the core concept, then solve 2 guided examples and 2 independent problems."
            elif topic["wrong"] >= 3:
                action = "Focus on debugging: review wrong attempts and explain the corrected approach in your own words."
            else:
                action = "Maintain momentum: solve one medium problem and one timed challenge."
            plan.append({"topic": topic["name"], "rate": topic["rate"], "action": action})
        intro = "Your practice priorities are ranked using your recorded solve rate, activity volume, and wrong-attempt patterns."
    return render_template("roadmap.html", plan=plan, intro=intro)


@app.route("/delete/<int:attempt_id>", methods=["POST"])
@login_required
def delete_attempt(attempt_id):
    with db_connection() as db:
        cursor = db.execute(
            "DELETE FROM attempts WHERE id = ? AND user_id = ?",
            (attempt_id, current_user_id()),
        )
    if cursor.rowcount:
        flash("Practice record deleted.", "info")
    else:
        flash("Practice record not found.", "warning")

    referrer = request.referrer
    if is_safe_redirect(referrer):
        return redirect(referrer)
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
