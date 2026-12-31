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
- SQLite for local development
- Jinja2 templates
- Bootstrap 5
- Vanilla JavaScript
- Pillow for validating uploaded profile images
- pytest

SQLite is convenient for local development. It is not suitable as the sole persistent database for serverless production deployments such as Vercel. Production PostgreSQL support will be introduced separately before deployment credentials are configured.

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

ALGO DNA currently uses SQLite locally. The database schema contains:

- `users`: account identity and password hash
- profile fields and avatar image data attached to each `users` row
- `attempts`: practice records owned by a user

Foreign keys, user IDs, and parameterized queries isolate and protect practice records.

Before public deployment:

1. Provision a managed PostgreSQL database.
2. Add `DATABASE_URL` to the production environment.
3. Export and review existing SQLite data.
4. Run a verified, transactional migration.
5. Configure a secure `SECRET_KEY`.
6. Add CSRF and additional production hardening.

Existing user data must not be deleted or overwritten during database migration. This migration requires explicit approval and production credentials.

The app applies an additive, idempotent SQLite schema update for profile fields on startup. Profile pictures are validated PNG, JPEG, GIF, or WebP images up to 2 MB and stored as BLOBs on the authenticated user's existing account row. This is compatible with the local SQLite setup, but avatars will not persist across serverless instances until a persistent production database is configured.

The current username/password registration does not collect email addresses. The profile therefore reports email as unavailable rather than displaying fabricated data or storing an unverified address.

## Deployment

Vercel or another serverless platform may host Flask when a persistent PostgreSQL database is configured. Do not point production at `algodna.db`.

Required environment variables:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Signs Flask sessions and should be unique, random, and private |
| `DATABASE_URL` | Production PostgreSQL connection URL; to be added with managed database support |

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
