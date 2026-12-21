# Movie Taste Intelligence

A beginner friendly Flask movie recommendation app. Users create accounts, rate movies, and get suggestions based on their ratings, similar users, popularity, genres, and optional filters. SQLite is used by default; PostgreSQL is optional.

## Features

- User signup, login, and logout
- Secure password hashing
- Add and update movie ratings with genre and movie details
- Hybrid recommendations and cold start suggestions
- Search and filters for recommendations
- Like, dislike, or hide recommendation feedback
- Optional OMDb movie metadata lookup
- Optional admin dashboard
- SQLite by default, PostgreSQL when `DATABASE_URL` is configured

## Technologies

Python, Flask, SQLAlchemy, SQLite/PostgreSQL, HTML, and CSS.

## Project structure

```text
movie-ai-app-main/
├── app.py
├── movie_ai_recommender.py
├── train_evaluate.py
├── backup_db.py
├── migrate_sqlite_to_postgres.py
├── requirements.txt
├── Procfile
├── templates/
├── static/styles.css
├── data/  (created at runtime; local data is ignored by Git)
└── logs/  (created at runtime; ignored by Git)
```

## Run locally on Windows (VS Code)

1. Install Python 3.10 or newer and open this folder in VS Code. Choose **Terminal → New Terminal**.
2. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If activation is blocked, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and activate again.
3. Install dependencies:

   ```powershell
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```
4. Set a required session secret in that terminal:

   ```powershell
   python -c "import secrets; print(secrets.token_hex(32))"
   $env:FLASK_SECRET_KEY = "paste-the-generated-value-here"
   ```
5. Start the app with `python app.py`.
6. Open **http://127.0.0.1:5000** and create an account on the signup page.

The app creates `data/movie_preferences.db` on first startup. This local file is excluded from Git.

## Environment variables

- `FLASK_SECRET_KEY` (required): random secret used to sign sessions.
- `ADMIN_USERNAME` and `ADMIN_PASSWORD` (optional): when both are set, creates that admin account on startup if absent. Use a unique password of at least 8 characters.
- `OMDB_API_KEY` (optional): enables automatic metadata lookup. The app works without it.
- `DATABASE_URL` (optional): SQLAlchemy URL for PostgreSQL. Leave unset to use SQLite.
- `PORT` (optional): defaults to 5000.
- `FLASK_DEBUG` (optional): set to `1` only for local debugging; off by default.

Do not commit `.env` files or real credentials. `.env.example` contains placeholders only.

## Recommendation evaluation

With the virtual environment active and `FLASK_SECRET_KEY` set, run `python train_evaluate.py`. It reports holdout hit rate at 5 and restores the held-out ratings after evaluation. Results depend on user rating data; with no suitable data it reports zero evaluated users. Run against a backup or disposable database because ratings are temporarily removed and restored.

## Upload to GitHub

Create a new empty repository on GitHub (skip adding another README/license), then from this project folder run:

```powershell
git init
git add .
git status
git commit -m "Prepare movie recommendation app"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```

Replace the remote URL with your repository URL. Before committing, check `git status` and make sure no database, `.env`, log, or personal data is listed.

## Notes

The migration helper reads `SQLITE_SOURCE` (default `data/movie_preferences.db`) and writes to the database configured by `DATABASE_URL`. Before migration, set `LEGACY_IMPORT_PASSWORD` to a temporary password of at least 8 characters; imported users receive that password, so communicate it privately and have each user change it before the database is exposed. Admin access is created only with explicit admin credentials.
