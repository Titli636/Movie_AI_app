import os
import sqlite3

from movie_ai_recommender import ENGINE, AppUser, Session, _ensure_user_session, _upsert_movie_and_rating_session, init_db
from sqlalchemy import select, text


def main() -> None:
    import_password = os.getenv("LEGACY_IMPORT_PASSWORD", "")
    if len(import_password) < 8:
        raise SystemExit("Set LEGACY_IMPORT_PASSWORD (at least 8 characters) to assign an initial password to imported users.")
    source = os.getenv("SQLITE_SOURCE", "data/movie_preferences.db")
    if not os.path.exists(source):
        print(f"SQLite source not found: {source}")
        return

    init_db()

    src = sqlite3.connect(source)
    src.row_factory = sqlite3.Row

    tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    with Session(ENGINE) as s:
        if {"app_users", "app_movies", "app_user_ratings", "app_movie_genres"}.issubset(tables):
            users = src.execute("SELECT id, username, role FROM app_users").fetchall()
            for u in users:
                uname = str(u["username"]).strip().lower()
                if not uname:
                    continue
                _ensure_user_session(s, uname, import_password, role=(u["role"] or "user"))
            s.commit()

            user_map = {
                r.username: r.id
                for r in s.execute(select(AppUser)).scalars().all()
            }

            ratings = src.execute(
                """
                SELECT u.username, m.title, r.rating, m.year, m.language, m.runtime_min, m.family_safe, m.mood
                FROM app_user_ratings r
                JOIN app_users u ON u.id=r.user_id
                JOIN app_movies m ON m.id=r.movie_id
                """
            ).fetchall()

            for row in ratings:
                uname = str(row["username"]).strip().lower()
                if uname not in user_map:
                    continue
                genre_rows = src.execute(
                    "SELECT genre FROM app_movie_genres g JOIN app_movies m ON m.id=g.movie_id WHERE m.title=?",
                    (row["title"],),
                ).fetchall()
                genres = [g["genre"] for g in genre_rows]
                meta = {
                    "year": row["year"],
                    "language": row["language"],
                    "runtime_min": row["runtime_min"],
                    "family_safe": row["family_safe"],
                    "mood": row["mood"],
                }
                _upsert_movie_and_rating_session(s, user_map[uname], row["title"], genres, float(row["rating"]), meta)
            s.commit()
        elif {"users", "movies", "movie_genres"}.issubset(tables):
            users = src.execute("SELECT id, username FROM users").fetchall()
            for u in users:
                uname = str(u["username"]).strip().lower()
                if not uname:
                    continue
                _ensure_user_session(s, uname, import_password, role="user")
            s.commit()

            user_map = {r.username: r.id for r in s.execute(select(AppUser)).scalars().all()}

            for u in users:
                uname = str(u["username"]).strip().lower()
                if uname not in user_map:
                    continue
                movies = src.execute("SELECT id, title, rating FROM movies WHERE user_id=?", (u["id"],)).fetchall()
                for m in movies:
                    genres = [
                        g["genre"]
                        for g in src.execute("SELECT genre FROM movie_genres WHERE movie_id=?", (m["id"],)).fetchall()
                    ]
                    _upsert_movie_and_rating_session(s, user_map[uname], m["title"], genres, float(m["rating"]), {})
            s.commit()
        else:
            print("No known source schema found in SQLite file.")
            return

        total_users = s.execute(text("SELECT COUNT(*) FROM app_users")).scalar_one()
        total_ratings = s.execute(text("SELECT COUNT(*) FROM app_user_ratings")).scalar_one()
        print(f"Migration complete. users={total_users}, ratings={total_ratings}")


if __name__ == "__main__":
    main()
