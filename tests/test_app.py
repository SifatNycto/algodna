from io import BytesIO
from datetime import date, timedelta

import pytest
from PIL import Image

import app as app_module


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test_algodna.db"
    monkeypatch.setattr(app_module, "DATABASE", str(db_path))
    app_module.app.config["TESTING"] = True
    app_module.init_db()
    with app_module.db_connection() as db:
        db.execute(
            "INSERT INTO users (id, username, password_hash) VALUES (?, ?, ?)",
            (1, "test-user", app_module.generate_password_hash("secret123")),
        )
    test_client = app_module.app.test_client()
    yield test_client


def auth_client(client):
    with client.session_transaction() as session:
        session["user_id"] = 1
        session["username"] = "test-user"
        session["profile_csrf_token"] = "test-csrf-token"
    return client


def test_brand_logo_and_favicon_are_served(client):
    page = client.get("/login")
    assert b'rel="icon" type="image/png" sizes="512x512" href="/static/algodna.png"' in page.data
    assert b'class="brand-logo" src="/static/algodna.png" alt=""' in page.data

    logo = client.get("/static/algodna.png")
    assert logo.status_code == 200
    assert logo.mimetype == "image/png"
    assert logo.data.startswith(b"\x89PNG\r\n\x1a\n")


def test_log_missing_date_returns_validation_response(client):
    response = auth_client(client).post("/log", data={
        "problem_name": "Two Sum",
        "platform": "LeetCode",
        "topic": "Arrays",
        "difficulty": "Easy",
        "result": "Solved",
        "attempts_count": "1",
        "wrong_attempts": "0",
        "solved_at": "",
    })

    assert response.status_code == 200
    assert b"Please complete all required fields" in response.data
    assert b"Two Sum" in response.data


def test_log_malformed_date_returns_validation_response(client):
    response = auth_client(client).post("/log", data={
        "problem_name": "Two Sum",
        "platform": "LeetCode",
        "topic": "Arrays",
        "difficulty": "Easy",
        "result": "Solved",
        "attempts_count": "1",
        "wrong_attempts": "0",
        "solved_at": "not-a-date",
    })

    assert response.status_code == 200
    assert b"Please enter a valid practice date" in response.data


def test_log_future_and_too_old_date_rejected(client):
    c = auth_client(client)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    for bad_date in (tomorrow, "1999-12-31"):
        res = c.post("/log", data={
            "problem_name": "Future Task",
            "platform": "CSES",
            "topics": ["Arrays"],
            "difficulty": "Easy",
            "result": "Solved",
            "attempts_count": "1",
            "wrong_attempts": "0",
            "solved_at": bad_date,
        })
        assert res.status_code == 200
        assert b"Please enter a valid practice date between" in res.data


def test_log_multiple_topics_and_analytics_do_not_double_count_total(client):
    c = auth_client(client)
    today = date.today().isoformat()

    res = c.post("/log", data={
        "problem_name": "Container With Most Water",
        "platform": "LeetCode",
        "topics": ["Arrays", "Two Pointers", "Greedy", "Math"],
        "difficulty": "Medium",
        "result": "Solved",
        "attempts_count": "3",
        "wrong_attempts": "2",
        "solved_at": today,
        "notes": "Shrink smaller height pointer.",
    }, follow_redirects=True)

    assert res.status_code == 200
    assert b"Problem added to your learning DNA." in res.data
    assert b"Container With Most Water" in res.data

    with app_module.db_connection() as db:
        attempt = db.execute("SELECT topic FROM attempts").fetchone()
        linked = [
            r["topic"] for r in db.execute("SELECT topic FROM attempt_topics ORDER BY topic").fetchall()
        ]
    assert attempt["topic"] == "Arrays, Two Pointers, Greedy, Math"
    assert linked == ["Arrays", "Greedy", "Math", "Two Pointers"]

    rows = app_module.fetch_attempts(1)
    analytics = app_module.build_analytics(rows)
    assert analytics["total"] == 1
    assert analytics["solved"] == 1
    assert analytics["wrong"] == 2
    assert analytics["topic_mentions"] == 4
    assert {t["name"] for t in analytics["topics"]} == {"Arrays", "Two Pointers", "Greedy", "Math"}


def test_log_requires_valid_topics(client):
    c = auth_client(client)
    today = date.today().isoformat()

    no_topic = c.post("/log", data={
        "problem_name": "No Topic",
        "platform": "Codeforces",
        "difficulty": "Easy",
        "result": "Solved",
        "attempts_count": "1",
        "wrong_attempts": "0",
        "solved_at": today,
    })
    assert b"select at least one topic" in no_topic.data

    bad_topic = c.post("/log", data={
        "problem_name": "Bad Topic",
        "platform": "Codeforces",
        "topics": ["Invented Topic"],
        "difficulty": "Easy",
        "result": "Solved",
        "attempts_count": "1",
        "wrong_attempts": "0",
        "solved_at": today,
    })
    assert b"valid algorithm topics" in bad_topic.data


def test_solved_vs_attempted_wrong_count_rules(client):
    c = auth_client(client)
    today = date.today().isoformat()

    solved_bad = c.post("/log", data={
        "problem_name": "Impossible Solve",
        "platform": "LeetCode",
        "topics": ["Arrays"],
        "difficulty": "Easy",
        "result": "Solved",
        "attempts_count": "2",
        "wrong_attempts": "2",
        "solved_at": today,
    })
    assert b"wrong attempts must be less than total attempts" in solved_bad.data

    attempted_ok = c.post("/log", data={
        "problem_name": "Still Trying",
        "platform": "LeetCode",
        "topics": ["Graphs"],
        "difficulty": "Hard",
        "result": "Attempted",
        "attempts_count": "2",
        "wrong_attempts": "2",
        "solved_at": today,
    }, follow_redirects=True)
    assert b"Problem added to your learning DNA." in attempted_ok.data


def test_delete_attempt_and_safe_redirect(client):
    c = auth_client(client)
    today = date.today().isoformat()

    c.post("/log", data={
        "problem_name": "Delete Me",
        "platform": "AtCoder",
        "topics": ["Sorting"],
        "difficulty": "Easy",
        "result": "Solved",
        "attempts_count": "1",
        "wrong_attempts": "0",
        "solved_at": today,
    })
    attempt_id = app_module.fetch_attempts(1)[0]["id"]

    res = c.post(
        f"/delete/{attempt_id}",
        headers={"Referer": "https://evil.example/phish"},
    )
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/")
    assert app_module.fetch_attempts(1) == []

    missing = c.post(f"/delete/{attempt_id}", follow_redirects=True)
    assert b"Practice record not found." in missing.data


def test_register_login_and_binary_theme_switch(client):
    dup = client.post("/register", data={
        "username": "TEST-USER",
        "password": "password123",
        "confirmation": "password123",
    })
    assert b"That username is already taken." in dup.data

    login_page = client.get("/login")
    assert login_page.status_code == 200
    assert b'role="switch"' in login_page.data
    assert b"ocean" not in login_page.data
    assert b"pwd-toggle" in login_page.data

    logged_in = client.post("/login", data={
        "username": "test-user",
        "password": "secret123",
    }, follow_redirects=True)
    assert logged_in.status_code == 200
    assert b"Decode your" in logged_in.data

    # Authenticated user visiting /login redirects to dashboard
    assert client.get("/login").status_code == 302


def test_stale_session_redirects_to_login(client):
    with client.session_transaction() as session:
        session["user_id"] = 9999
        session["username"] = "ghost"
    res = client.get("/")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/login")


def test_postgres_connection_converts_parameter_placeholders():
    class RecordingConnection:
        def execute(self, query, parameters):
            return query, parameters

    connection = app_module.PostgresConnection(RecordingConnection())
    query, parameters = connection.execute(
        "SELECT * FROM users WHERE id = ? AND username = ?",
        (7, "solver"),
    )

    assert query == "SELECT * FROM users WHERE id = %s AND username = %s"
    assert parameters == (7, "solver")


def test_postgres_connection_executes_batches_with_a_cursor():
    class RecordingCursor:
        def executemany(self, query, parameters):
            return query, parameters

    class RecordingConnection:
        def cursor(self):
            return RecordingCursor()

    connection = app_module.PostgresConnection(RecordingConnection())
    query, parameters = connection.executemany(
        "INSERT INTO attempt_topics (attempt_id, topic) VALUES (?, ?)",
        [(7, "Arrays"), (7, "Graphs")],
    )

    assert query == "INSERT INTO attempt_topics (attempt_id, topic) VALUES (%s, %s)"
    assert parameters == [(7, "Arrays"), (7, "Graphs")]


def test_vercel_requires_a_persistent_database_url(monkeypatch):
    monkeypatch.setattr(app_module, "DATABASE_URL", "")
    monkeypatch.setenv("VERCEL", "1")

    with pytest.raises(RuntimeError, match="DATABASE_URL must be configured on Vercel"):
        app_module.get_db()


def test_registration_reports_database_write_failure_safely(client, monkeypatch):
    class FailedTransaction:
        def __enter__(self):
            raise app_module.sqlite3.OperationalError("database is read-only")

        def __exit__(self, exc_type, exc_value, traceback):
            return False

    monkeypatch.setattr(app_module, "db_connection", FailedTransaction)
    response = client.post("/register", data={
        "username": "new-user",
        "password": "secret123",
        "confirmation": "secret123",
    })

    assert response.status_code == 200
    assert b"Sign up is temporarily unavailable" in response.data
    assert b"database is read-only" not in response.data


def test_backfill_legacy_single_topic_rows(client):
    with app_module.db_connection() as db:
        db.execute("""
            INSERT INTO attempts
            (user_id, problem_name, platform, topic, difficulty, result,
             attempts_count, wrong_attempts, notes, solved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (1, "Legacy Problem", "CSES", "Arrays, Binary Search", "Easy", "Solved", 1, 0, "", "2026-01-10"))
    app_module.init_db()
    rows = app_module.fetch_attempts(1)
    assert rows[0]["topics"] == ["Arrays", "Binary Search"]


def test_profile_routes_require_authentication(client):
    assert client.get("/profile").status_code == 302
    assert client.get("/profile/edit").status_code == 302
    assert client.get("/profile/avatar").status_code == 302


def test_profile_edit_form_has_csrf_protection(client):
    c = auth_client(client)
    edit_page = c.get("/profile/edit")
    assert edit_page.status_code == 200
    assert b'name="csrf_token" value="test-csrf-token"' in edit_page.data

    rejected = c.post("/profile/edit", data={
        "full_name": "Should Not Save",
        "username": "test-user",
    })
    assert rejected.status_code == 302
    assert rejected.headers["Location"].endswith("/profile/edit")
    with app_module.db_connection() as db:
        user = db.execute("SELECT full_name FROM users WHERE id = 1").fetchone()
    assert user["full_name"] == ""


def test_profile_edits_persist_after_login_and_preserve_existing_records(client):
    with app_module.db_connection() as db:
        created_at_before = db.execute(
            "SELECT created_at FROM users WHERE id = 1"
        ).fetchone()["created_at"]
        db.execute("""
            INSERT INTO attempts
            (user_id, problem_name, platform, topic, difficulty, result,
             attempts_count, wrong_attempts, notes, solved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (1, "Keep Me", "CSES", "Graphs", "Easy", "Solved", 1, 0, "", "2026-12-30"))

    c = auth_client(client)
    response = c.post("/profile/edit", data={
        "csrf_token": "test-csrf-token",
        "full_name": "Ada Lovelace",
        "username": "ada_code",
        "bio": "Learning algorithms one problem at a time.",
        "location": "London",
        "website": "https://example.com",
    })
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")

    with app_module.db_connection() as db:
        profile = db.execute(
            "SELECT username, full_name, bio, location, website, created_at FROM users WHERE id = 1"
        ).fetchone()
        attempt_count = db.execute("SELECT COUNT(*) FROM attempts WHERE user_id = 1").fetchone()[0]
    assert profile["username"] == "ada_code"
    assert profile["full_name"] == "Ada Lovelace"
    assert profile["bio"] == "Learning algorithms one problem at a time."
    assert profile["location"] == "London"
    assert profile["website"] == "https://example.com"
    assert profile["created_at"] == created_at_before
    assert attempt_count == 1

    c.get("/logout")
    logged_in = c.post("/login", data={
        "username": "ada_code",
        "password": "secret123",
    }, follow_redirects=True)
    assert logged_in.status_code == 200
    profile_page = c.get("/profile")
    assert b"Ada Lovelace" in profile_page.data
    assert b"@ada_code" in profile_page.data
    assert b"Keep Me" not in profile_page.data


def test_profile_username_uniqueness_and_validation(client):
    with app_module.db_connection() as db:
        db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            ("other_user", app_module.generate_password_hash("secret123")),
        )

    c = auth_client(client)
    duplicate = c.post("/profile/edit", data={
        "csrf_token": "test-csrf-token",
        "full_name": "Test",
        "username": "OTHER_USER",
        "bio": "",
        "location": "",
        "website": "",
    })
    assert b"That username is already taken." in duplicate.data

    invalid = c.post("/profile/edit", data={
        "csrf_token": "test-csrf-token",
        "full_name": "Test",
        "username": "bad username",
        "bio": "",
        "location": "",
        "website": "javascript:alert(1)",
    })
    assert b"Username must be 3" in invalid.data
    assert b"Website must be a complete" in invalid.data

    with app_module.db_connection() as db:
        usernames = db.execute("SELECT username FROM users ORDER BY id").fetchall()
    assert [row["username"] for row in usernames] == ["test-user", "other_user"]


def test_profile_changes_are_scoped_to_authenticated_user(client):
    with app_module.db_connection() as db:
        db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            ("second_user", app_module.generate_password_hash("secret123")),
        )

    c = auth_client(client)
    response = c.post("/profile/edit", data={
        "csrf_token": "test-csrf-token",
        "user_id": "2",
        "full_name": "Only My Profile",
        "username": "test-user",
        "bio": "",
        "location": "",
        "website": "",
    })
    assert response.status_code == 302

    with app_module.db_connection() as db:
        users = db.execute(
            "SELECT id, username, full_name FROM users ORDER BY id"
        ).fetchall()
    assert [(row["username"], row["full_name"]) for row in users] == [
        ("test-user", "Only My Profile"),
        ("second_user", ""),
    ]


def test_avatar_upload_preview_retrieval_and_removal(client):
    c = auth_client(client)
    image_buffer = BytesIO()
    Image.new("RGB", (4, 4), color=(30, 120, 75)).save(image_buffer, format="PNG")

    saved = c.post("/profile/edit", data={
        "csrf_token": "test-csrf-token",
        "full_name": "Test User",
        "username": "test-user",
        "bio": "",
        "location": "",
        "website": "",
        "avatar": (BytesIO(image_buffer.getvalue()), "avatar.png"),
    })
    assert saved.status_code == 302, saved.get_data(as_text=True)

    c.get("/logout")
    relogged = c.post("/login", data={
        "username": "test-user",
        "password": "secret123",
    })
    assert relogged.status_code == 302
    with c.session_transaction() as session:
        session["profile_csrf_token"] = "test-csrf-token"
    profile_page = c.get("/profile")
    assert b"/profile/avatar" in profile_page.data
    avatar_response = c.get("/profile/avatar")
    assert avatar_response.status_code == 200
    assert avatar_response.mimetype == "image/png"
    assert avatar_response.headers["Cache-Control"] == "private, no-store"
    assert avatar_response.data == image_buffer.getvalue()

    with app_module.db_connection() as db:
        db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            ("second_user", app_module.generate_password_hash("secret123")),
        )
    with c.session_transaction() as session:
        session["user_id"] = 2
    assert c.get("/profile/avatar").status_code == 404
    assert b"@second_user" in c.get("/profile").data

    with c.session_transaction() as session:
        session["user_id"] = 1
    assert c.get("/profile/avatar").data == image_buffer.getvalue()

    replacement_buffer = BytesIO()
    Image.new("RGB", (4, 4), color=(200, 80, 40)).save(replacement_buffer, format="PNG")
    replaced = c.post("/profile/edit", data={
        "csrf_token": "test-csrf-token",
        "full_name": "Test User",
        "username": "test-user",
        "bio": "",
        "location": "",
        "website": "",
        "avatar": (BytesIO(replacement_buffer.getvalue()), "replacement.png"),
    })
    assert replaced.status_code == 302
    assert c.get("/profile/avatar").data == replacement_buffer.getvalue()

    removed = c.post("/profile/edit", data={
        "csrf_token": "test-csrf-token",
        "full_name": "Test User",
        "username": "test-user",
        "bio": "",
        "location": "",
        "website": "",
        "remove_avatar": "1",
    })
    assert removed.status_code == 302
    assert c.get("/profile/avatar").status_code == 404

    with app_module.db_connection() as db:
        user = db.execute(
            "SELECT avatar_data, avatar_mime FROM users WHERE id = 1"
        ).fetchone()
    assert user["avatar_data"] is None
    assert user["avatar_mime"] is None


def test_avatar_rejects_invalid_and_oversized_images(client):
    c = auth_client(client)
    form = {
        "csrf_token": "test-csrf-token",
        "full_name": "",
        "username": "test-user",
        "bio": "",
        "location": "",
        "website": "",
    }
    invalid = c.post("/profile/edit", data={
        **form,
        "avatar": (BytesIO(b"not an image"), "fake.png"),
    })
    assert b"not a valid supported image" in invalid.data

    oversized = c.post("/profile/edit", data={
        **form,
        "avatar": (BytesIO(b"x" * (app_module.MAX_AVATAR_BYTES + 1)), "large.png"),
    })
    assert b"must be 2 MB or smaller" in oversized.data

    with app_module.db_connection() as db:
        user = db.execute(
            "SELECT username, avatar_data FROM users WHERE id = 1"
        ).fetchone()
    assert user["username"] == "test-user"
    assert user["avatar_data"] is None
