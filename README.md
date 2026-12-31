# ALGO DNA

**Decode Your Thinking. Engineer Your Progress.**

ALGO DNA is a competitive programming practice tracker that turns personal problem-solving records into clear progress insights, topic analysis, and a rule-based practice roadmap.

## Features

- Secure username and password authentication
- Practice logging with platform, topic, difficulty, result, attempts, wrong attempts, date, and notes
- Dashboard statistics and recent activity
- Topic and difficulty performance insights
- Personalized, rule-based practice recommendations
- Persistent profile details and private profile-picture uploads
- Responsive light, dark, and ocean themes
- Persistent theme preference
- Data-isolated practice records for each user

## Technology

- Python 3
- Flask
- SQLite for local development; PostgreSQL for persistent production storage
- Jinja2 templates
- Bootstrap 5
- Vanilla JavaScript
- Pillow for validating uploaded profile images
- pytest

SQLite is convenient for local development. Vercel deployments require a managed PostgreSQL database because serverless function filesystems are not persistent.

## Project Structure

```text
app.py                 Flask application and routes
static/styles.css      Design system and responsive themes
templates/             Jinja pages and shared layout
tests/                 Automated application tests
requirements.txt       Python dependencies
.env.example           Example environment configuration
.gitignore             Generated, local, and secret files excluded from Git
algodna.db             Local SQLite database, ignored and not for production
```

## Local Setup

### 1. Create a virtual environment

```powershell
cd D:\algodna
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure the environment

Copy the example file and create a long, private secret:

```powershell
Copy-Item .env.example .env
```

Set `SECRET_KEY` to a random value in `.env`. For a local shell, a temporary secret can be generated with:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Do not commit `.env` or database credentials.

### 4. Run the development server

```powershell
flask --app app run --debug
```

Open <http://127.0.0.1:5000>.

The first run initializes `algodna.db` locally. It will not be tracked by Git.

## Testing

Run the automated test suite from the project directory:

```powershell
pytest
```

Useful targeted testing:

```powershell
pytest tests/test_app.py -v
```

### Manual smoke test

1. Register a new account.
2. Log in.
3. Open **Log practice**.
4. Enter a valid practice date using the browser date picker.
5. Submit the record and confirm the redirect to the dashboard.
6. Verify the total, solved status, recent activity, insights, and roadmap.
7. Submit empty or malformed date values and confirm they display an inline-style flash error instead of HTTP 500.
8. Log out and verify protected dashboard, log, insights, and roadmap routes require login.

## Theme Selection

The theme control cycles through:

- Light
- Dark
- Ocean

The selected preference is stored in browser local storage. When no preference exists, the system color scheme is used on the first visit.

## Database Notes

ALGO DNA uses SQLite locally and PostgreSQL when `DATABASE_URL` is set. The schema contains:

- `users`: account identity and password hash
- profile fields and avatar image data attached to each `users` row
- `attempts`: practice records owned by a user

Foreign keys, user IDs, and parameterized queries isolate and protect practice records.

To deploy on Vercel:

1. Provision a managed PostgreSQL database (for example Neon or Supabase).
2. Copy its TLS-enabled connection URL into Vercel Project Settings → Environment Variables as `DATABASE_URL`.
3. Set a long, random `SECRET_KEY` in the same Vercel environment.
4. Redeploy after setting the variables.

The app creates the required PostgreSQL tables and additive profile columns at startup. A new PostgreSQL database starts empty. Existing SQLite records are not automatically copied; review and approve a separate transactional data migration before switching users or production traffic. Do not delete the SQLite file while it contains records.

The app applies an additive, idempotent schema update on startup. Profile pictures are validated PNG, JPEG, GIF, or WebP images up to 2 MB and stored as BLOBs on the authenticated user's existing account row. They persist with either local SQLite or production PostgreSQL.

The current username/password registration does not collect email addresses. The profile therefore reports email as unavailable rather than displaying fabricated data or storing an unverified address.

## Deployment

Vercel or another serverless platform may host Flask when a persistent PostgreSQL database is configured. Do not point production at `algodna.db`.

Required environment variables:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Signs Flask sessions and should be unique, random, and private |
| `DATABASE_URL` | Optional locally (SQLite is used when unset); required on Vercel and must be a TLS-enabled PostgreSQL URL |

Before deployment, set environment variables in the hosting platform and never commit them to the repository.

## Security Notes

- Passwords are hashed before storage.
- Practice queries are scoped by authenticated user ID.
- SQL values use parameterized queries.
- Profile changes require a session-bound CSRF token.
- Secrets belong in environment variables.
- CSRF protection for the rest of the existing forms and production cookie hardening remain future work.

## Limitations

- Roadmap recommendations use transparent rule-based logic, not machine learning.
- SQLite is local-only and unsuitable for persistent serverless storage.
- Practice history filtering and editing are not yet implemented.
- External charts and data visualizations are not yet integrated.
