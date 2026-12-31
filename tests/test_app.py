from app import app


def authenticated_client():
    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = 1
        session["username"] = "test-user"
    return client


def test_log_missing_date_returns_validation_response():
    response = authenticated_client().post("/log", data={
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


def test_log_malformed_date_returns_validation_response():
    response = authenticated_client().post("/log", data={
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
