import json
import math
import os
import random
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint, create_engine, func, inspect, select, text
from sqlalchemy.orm import Session, declarative_base
from werkzeug.security import check_password_hash, generate_password_hash


DATA_DIR = Path("data")
JSON_FILE = DATA_DIR / "movie_preferences.json"

GENRE_ALIASES = {
    "scifi": "sci-fi",
    "science fiction": "sci-fi",
    "sci fi": "sci-fi",
    "romcom": "romance",
    "rom-com": "romance",
}

MOOD_TO_GENRES = {
    "feel-good": ["comedy", "family", "romance"],
    "dark": ["thriller", "crime", "horror"],
    "mind-bending": ["sci-fi", "mystery", "thriller"],
    "adventure": ["action", "adventure", "fantasy"],
}

Base = declarative_base()


class AppUser(Base):
    __tablename__ = "app_users"
    id = Column(Integer, primary_key=True)
    username = Column(String(120), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="user")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AppMovie(Base):
    __tablename__ = "app_movies"
    id = Column(Integer, primary_key=True)
    title = Column(String(255), nullable=False, unique=True)
    title_norm = Column(String(255), nullable=False, unique=True)
    year = Column(Integer)
    language = Column(String(50))
    runtime_min = Column(Integer)
    family_safe = Column(Boolean, nullable=False, default=False)
    mood = Column(String(50))
    source = Column(String(30), nullable=False, default="manual")


class AppMovieGenre(Base):
    __tablename__ = "app_movie_genres"
    movie_id = Column(Integer, ForeignKey("app_movies.id", ondelete="CASCADE"), primary_key=True)
    genre = Column(String(80), primary_key=True)


class AppUserRating(Base):
    __tablename__ = "app_user_ratings"
    user_id = Column(Integer, ForeignKey("app_users.id", ondelete="CASCADE"), primary_key=True)
    movie_id = Column(Integer, ForeignKey("app_movies.id", ondelete="CASCADE"), primary_key=True)
    rating = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AppFeedback(Base):
    __tablename__ = "app_feedback"
    user_id = Column(Integer, ForeignKey("app_users.id", ondelete="CASCADE"), primary_key=True)
    movie_id = Column(Integer, ForeignKey("app_movies.id", ondelete="CASCADE"), primary_key=True)
    feedback = Column(String(30), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "movie_id", name="uq_feedback_user_movie"),)


def _resolve_database_url() -> str:
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        return "sqlite:///data/movie_preferences.db"
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://") and "+psycopg" not in raw:
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


ENGINE = create_engine(_resolve_database_url(), future=True, pool_pre_ping=True)


def canonicalize_genre(genre: str) -> str:
    cleaned = str(genre).strip().lower().replace("_", " ")
    return GENRE_ALIASES.get(cleaned, cleaned)


def normalize_genres(raw: str) -> List[str]:
    parts = [canonicalize_genre(g) for g in raw.split(",")]
    return [g for g in parts if g]


def _title_norm(title: str) -> str:
    return title.strip().lower()


def _to_bool(value) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def init_db() -> None:
    Base.metadata.create_all(ENGINE)
    with Session(ENGINE) as s:
        has_any = s.scalar(select(func.count()).select_from(AppUserRating)) or 0
        admin_username = os.getenv("ADMIN_USERNAME", "").strip().lower()
        admin_password = os.getenv("ADMIN_PASSWORD", "")
        if admin_username and admin_password and not s.scalar(select(AppUser).where(AppUser.username == admin_username)):
            s.add(AppUser(username=admin_username, password_hash=generate_password_hash(admin_password), role="admin"))
            s.commit()



def _ensure_user_session(s: Session, username: str, password: str, role: str = "user") -> None:
    row = s.execute(select(AppUser).where(AppUser.username == username)).scalar_one_or_none()
    if row:
        return
    s.add(AppUser(username=username, password_hash=generate_password_hash(password), role=role))


def register_user(username: str, password: str) -> Tuple[bool, str]:
    username = username.strip().lower()
    if len(username) < 3:
        return False, "Username must be at least 3 characters."
    if len(password) < 8:
        return False, "Password must be at least 8 characters."

    with Session(ENGINE) as s:
        if s.execute(select(AppUser).where(AppUser.username == username)).scalar_one_or_none():
            return False, "Username already exists."
        s.add(AppUser(username=username, password_hash=generate_password_hash(password), role="user"))
        s.commit()
    return True, "Account created. Please log in."


def authenticate_user(username: str, password: str) -> Optional[Dict]:
    with Session(ENGINE) as s:
        user = s.execute(select(AppUser).where(AppUser.username == username.strip().lower())).scalar_one_or_none()
        if not user or not check_password_hash(user.password_hash, password):
            return None
        return {"id": user.id, "username": user.username, "role": user.role}


def get_user_by_id(user_id: int) -> Optional[Dict]:
    with Session(ENGINE) as s:
        user = s.get(AppUser, user_id)
        if not user:
            return None
        return {"id": user.id, "username": user.username, "role": user.role}


def get_user_by_username(username: str) -> Optional[Dict]:
    with Session(ENGINE) as s:
        user = s.execute(select(AppUser).where(AppUser.username == username.strip().lower())).scalar_one_or_none()
        if not user:
            return None
        return {"id": user.id, "username": user.username, "role": user.role}


def fetch_movie_metadata_from_omdb(title: str) -> Dict:
    api_key = os.getenv("OMDB_API_KEY", "").strip()
    if not api_key:
        return {}
    query = urllib.parse.urlencode({"t": title, "apikey": api_key})
    try:
        with urllib.request.urlopen(f"https://www.omdbapi.com/?{query}", timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:
        return {}

    if data.get("Response") != "True":
        return {}

    runtime = data.get("Runtime", "").split(" ")[0]
    runtime_min = int(runtime) if runtime.isdigit() else None
    genres = normalize_genres(data.get("Genre", "").replace("/", ","))
    return {
        "year": int(data["Year"]) if str(data.get("Year", "")).isdigit() else None,
        "language": (data.get("Language") or "").split(",")[0].strip().lower() or None,
        "runtime_min": runtime_min,
        "family_safe": data.get("Rated") in {"G", "PG", "U"},
        "mood": None,
        "genres": genres,
        "source": "omdb",
    }


def _upsert_movie_and_rating_session(s: Session, user_id: int, title: str, genres: List[str], rating: float, metadata: Dict) -> Tuple[bool, str]:
    t = title.strip()
    if not t:
        return False, "Movie title required."

    auto_meta = fetch_movie_metadata_from_omdb(t)
    merged_genres = list(dict.fromkeys([canonicalize_genre(g) for g in genres if str(g).strip()] + auto_meta.get("genres", [])))
    if not merged_genres:
        return False, "At least one genre is required."

    year = metadata.get("year") or auto_meta.get("year")
    language = (metadata.get("language") or auto_meta.get("language") or "").strip().lower() or None
    runtime_min = metadata.get("runtime_min") or auto_meta.get("runtime_min")
    family_safe = _to_bool(metadata.get("family_safe", auto_meta.get("family_safe", False)))
    mood = (metadata.get("mood") or auto_meta.get("mood") or "").strip().lower() or None
    source = auto_meta.get("source", "manual")

    movie = s.execute(select(AppMovie).where(AppMovie.title_norm == _title_norm(t))).scalar_one_or_none()
    if not movie:
        movie = AppMovie(
            title=t,
            title_norm=_title_norm(t),
            year=int(year) if str(year).isdigit() else None,
            language=language,
            runtime_min=int(runtime_min) if str(runtime_min).isdigit() else None,
            family_safe=family_safe,
            mood=mood,
            source=source,
        )
        s.add(movie)
        s.flush()
    else:
        if str(year).isdigit() and not movie.year:
            movie.year = int(year)
        if language and not movie.language:
            movie.language = language
        if str(runtime_min).isdigit() and not movie.runtime_min:
            movie.runtime_min = int(runtime_min)
        if mood and not movie.mood:
            movie.mood = mood
        movie.family_safe = family_safe or bool(movie.family_safe)

    existing_genres = {g.genre for g in s.execute(select(AppMovieGenre).where(AppMovieGenre.movie_id == movie.id)).scalars().all()}
    for g in merged_genres:
        if g not in existing_genres:
            s.add(AppMovieGenre(movie_id=movie.id, genre=g))

    rating_row = s.execute(
        select(AppUserRating).where(AppUserRating.user_id == user_id, AppUserRating.movie_id == movie.id)
    ).scalar_one_or_none()
    if rating_row:
        rating_row.rating = float(rating)
        return True, "Existing movie rating updated (duplicate protected)."

    s.add(AppUserRating(user_id=user_id, movie_id=movie.id, rating=float(rating)))
    return True, "Movie saved."


def add_or_update_rating(user_id: int, title: str, genres: List[str], rating: float, metadata: Dict) -> Tuple[bool, str]:
    try:
        r = float(rating)
    except ValueError:
        r = 3.0
    if r < 1 or r > 5:
        r = 3.0

    with Session(ENGINE) as s:
        ok, msg = _upsert_movie_and_rating_session(s, user_id, title, genres, r, metadata)
        if ok:
            s.commit()
        return ok, msg


def get_user_movies(user_id: int) -> List[Dict]:
    with Session(ENGINE) as s:
        rows = s.execute(
            text(
                """
                SELECT m.id AS movie_id, m.title, r.rating, m.year, m.language, m.runtime_min, m.family_safe, m.mood
                FROM app_user_ratings r
                JOIN app_movies m ON m.id=r.movie_id
                WHERE r.user_id=:uid
                ORDER BY r.updated_at DESC
                """
            ),
            {"uid": user_id},
        ).mappings().all()

        result = []
        for row in rows:
            genres = [
                g["genre"]
                for g in s.execute(text("SELECT genre FROM app_movie_genres WHERE movie_id=:mid"), {"mid": row["movie_id"]}).mappings().all()
            ]
            result.append(
                {
                    "movie_id": row["movie_id"],
                    "title": row["title"],
                    "genres": genres,
                    "rating": float(row["rating"]),
                    "year": row["year"],
                    "language": row["language"],
                    "runtime_min": row["runtime_min"],
                    "family_safe": 1 if row["family_safe"] else 0,
                    "mood": row["mood"],
                }
            )
        return result


def get_genre_profile(user_id: int) -> Dict[str, float]:
    profile: Dict[str, float] = defaultdict(float)
    for m in get_user_movies(user_id):
        for g in m["genres"]:
            profile[g] += m["rating"]
    return dict(profile)


def most_liked_genres(profile: Dict[str, float], top_n: int = 3) -> List[Tuple[str, float]]:
    return sorted(profile.items(), key=lambda x: x[1], reverse=True)[:top_n]


def _build_rating_matrix() -> Tuple[Dict[int, Dict[int, float]], Dict[int, Dict]]:
    ratings_by_user: Dict[int, Dict[int, float]] = defaultdict(dict)
    movies: Dict[int, Dict] = {}

    with Session(ENGINE) as s:
        for row in s.execute(text("SELECT user_id, movie_id, rating FROM app_user_ratings")).mappings().all():
            ratings_by_user[row["user_id"]][row["movie_id"]] = float(row["rating"])

        mrows = s.execute(text("SELECT id, title, year, language, runtime_min, family_safe, mood FROM app_movies")).mappings().all()
        for row in mrows:
            genres = [
                g["genre"]
                for g in s.execute(text("SELECT genre FROM app_movie_genres WHERE movie_id=:mid"), {"mid": row["id"]}).mappings().all()
            ]
            movies[row["id"]] = {
                "title": row["title"],
                "year": row["year"],
                "language": row["language"],
                "runtime_min": row["runtime_min"],
                "family_safe": 1 if row["family_safe"] else 0,
                "mood": row["mood"],
                "genres": genres,
            }

    return dict(ratings_by_user), movies


def _cosine(a: Dict[int, float], b: Dict[int, float]) -> float:
    common = set(a).intersection(b)
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(a[k] * a[k] for k in common))
    nb = math.sqrt(sum(b[k] * b[k] for k in common))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _popularity_scores(ratings_by_user: Dict[int, Dict[int, float]]) -> Dict[int, float]:
    sums: Dict[int, float] = defaultdict(float)
    cnts: Dict[int, int] = defaultdict(int)
    for items in ratings_by_user.values():
        for mid, rating in items.items():
            sums[mid] += rating
            cnts[mid] += 1

    result = {}
    for mid in sums:
        result[mid] = 0.8 * (sums[mid] / cnts[mid]) + 0.2 * min(cnts[mid], 5)
    return result


def save_feedback(user_id: int, movie_id: int, feedback: str) -> None:
    if feedback not in {"like", "dislike", "not_interested"}:
        return
    with Session(ENGINE) as s:
        row = s.execute(
            select(AppFeedback).where(AppFeedback.user_id == user_id, AppFeedback.movie_id == movie_id)
        ).scalar_one_or_none()
        if row:
            row.feedback = feedback
        else:
            s.add(AppFeedback(user_id=user_id, movie_id=movie_id, feedback=feedback))
        s.commit()


def _get_user_feedback_map(user_id: int) -> Dict[int, str]:
    with Session(ENGINE) as s:
        rows = s.execute(select(AppFeedback).where(AppFeedback.user_id == user_id)).scalars().all()
        return {r.movie_id: r.feedback for r in rows}


def _passes_filters(movie: Dict, filters: Dict) -> bool:
    search = str(filters.get("search", "")).strip().lower()
    if search and search not in movie["title"].lower():
        return False

    language = str(filters.get("language", "")).strip().lower()
    if language and (movie.get("language") or "").lower() != language:
        return False

    mood = str(filters.get("mood", "")).strip().lower()
    if mood and (movie.get("mood") or "") != mood:
        mapped = set(MOOD_TO_GENRES.get(mood, []))
        if not mapped.intersection(set(movie.get("genres", []))):
            return False

    year_min = str(filters.get("year_min", "")).strip()
    if year_min.isdigit() and movie.get("year") and movie["year"] < int(year_min):
        return False

    runtime_max = str(filters.get("runtime_max", "")).strip()
    if runtime_max.isdigit() and movie.get("runtime_min") and movie["runtime_min"] > int(runtime_max):
        return False

    if _to_bool(filters.get("family_safe", False)) and int(movie.get("family_safe") or 0) != 1:
        return False

    return True


def _explain_recommendation(movie: Dict, top_genres: set, collab: float, pop: float) -> str:
    overlap = top_genres.intersection(set(movie.get("genres", [])))
    bits = []
    if overlap:
        bits.append("matches your top genres: " + ", ".join(sorted(overlap)))
    bits.append(f"similar users rated it high ({collab:.2f})")
    bits.append(f"overall popularity signal {pop:.2f}")
    return "; ".join(bits)


def cold_start_recommendations(user_id: int, filters: Optional[Dict], top_n: int = 5) -> List[Dict]:
    filters = filters or {}
    ratings_by_user, movies = _build_rating_matrix()
    seen = set(ratings_by_user.get(user_id, {}).keys())
    popularity = _popularity_scores(ratings_by_user)
    pref_genres = set(normalize_genres(str(filters.get("preferred_genres", ""))))

    ranked = []
    for mid, movie in movies.items():
        if mid in seen:
            continue
        if pref_genres and not pref_genres.intersection(set(movie.get("genres", []))):
            continue
        if not _passes_filters(movie, filters):
            continue
        score = popularity.get(mid, 0.0)
        if pref_genres.intersection(set(movie.get("genres", []))):
            score += 0.6
        ranked.append(
            {
                "movie_id": mid,
                "title": movie["title"],
                "score": score,
                "explanation": "cold-start recommendation based on popularity and selected genres",
            }
        )
    ranked.sort(key=lambda x: x["score"], reverse=True)
    return ranked[:top_n]


def rewatch_recommendations(user_id: int, filters: Optional[Dict], top_n: int = 5) -> List[Dict]:
    filters = filters or {}
    user_movies = get_user_movies(user_id)
    ranked = []

    for m in user_movies:
        movie = {
            "title": m["title"],
            "year": m.get("year"),
            "language": m.get("language"),
            "runtime_min": m.get("runtime_min"),
            "family_safe": m.get("family_safe", 0),
            "mood": m.get("mood"),
            "genres": m.get("genres", []),
        }
        if not _passes_filters(movie, filters):
            continue

        ranked.append(
            {
                "movie_id": m["movie_id"],
                "title": m["title"],
                "score": float(m["rating"]),
                "explanation": "no unseen match found; suggested from your own high-rated movies",
            }
        )

    ranked.sort(key=lambda x: x["score"], reverse=True)
    return ranked[:top_n]


def recommend_hybrid(user_id: int, top_n: int = 5, filters: Optional[Dict] = None) -> Tuple[List[Dict], str]:
    filters = filters or {}
    ratings_by_user, movies = _build_rating_matrix()
    if user_id not in ratings_by_user:
        return [], "cold_start"
    if len(ratings_by_user) <= 1:
        return [], "single_user"

    seen = set(ratings_by_user[user_id].keys())
    profile = get_genre_profile(user_id)
    top_genres = {g for g, _ in most_liked_genres(profile, top_n=4)}
    feedback = _get_user_feedback_map(user_id)

    sims = []
    for uid, vec in ratings_by_user.items():
        if uid == user_id:
            continue
        sim = _cosine(ratings_by_user[user_id], vec)
        if sim > 0:
            sims.append((uid, sim))
    sims.sort(key=lambda x: x[1], reverse=True)

    if not sims:
        recs = cold_start_recommendations(user_id, filters, top_n)
        if recs:
            return recs, "cold_start"

        rewatch = rewatch_recommendations(user_id, filters, top_n)
        if rewatch:
            return rewatch, "rewatch"

        return [], "no_similar_users"

    popularity = _popularity_scores(ratings_by_user)
    collab_scores: Dict[int, float] = defaultdict(float)
    collab_weights: Dict[int, float] = defaultdict(float)

    for uid, sim in sims[:8]:
        for mid, rating in ratings_by_user[uid].items():
            if mid in seen:
                continue
            collab_scores[mid] += sim * rating
            collab_weights[mid] += sim

    ranked = []
    for mid, total in collab_scores.items():
        if collab_weights[mid] <= 0:
            continue
        collab = total / collab_weights[mid]
        pop = popularity.get(mid, 0.0)
        genre_bonus = 0.4 if top_genres.intersection(set(movies[mid].get("genres", []))) else 0.0
        score = 0.65 * collab + 0.25 * pop + 0.10 * genre_bonus

        if feedback.get(mid) == "not_interested":
            continue
        if feedback.get(mid) == "dislike":
            score -= 1.0
        if feedback.get(mid) == "like":
            score += 0.4

        if not _passes_filters(movies[mid], filters):
            continue

        ranked.append(
            {
                "movie_id": mid,
                "title": movies[mid]["title"],
                "score": score,
                "explanation": _explain_recommendation(movies[mid], top_genres, collab, pop),
            }
        )

    ranked.sort(key=lambda x: x["score"], reverse=True)
    if ranked:
        return ranked[:top_n], "ok"

    recs = cold_start_recommendations(user_id, filters, top_n)
    if recs:
        return recs, "cold_start"

    rewatch = rewatch_recommendations(user_id, filters, top_n)
    if rewatch:
        return rewatch, "rewatch"

    return [], "no_unseen_movies"


def evaluate_model(k: int = 5, seed: int = 42) -> Dict[str, float]:
    ratings_by_user, _ = _build_rating_matrix()
    users = [u for u, items in ratings_by_user.items() if len(items) >= 2]
    if not users:
        return {"evaluated_users": 0.0, "hit_rate_at_k": 0.0}

    rng = random.Random(seed)
    holdouts = []
    for uid in users:
        mid = rng.choice(list(ratings_by_user[uid].keys()))
        holdouts.append((uid, mid, ratings_by_user[uid][mid]))

    with Session(ENGINE) as s:
        for uid, mid, _ in holdouts:
            row = s.execute(
                select(AppUserRating).where(AppUserRating.user_id == uid, AppUserRating.movie_id == mid)
            ).scalar_one_or_none()
            if row:
                s.delete(row)
        s.commit()

    hits = 0
    evaluated = 0
    try:
        for uid, mid, _ in holdouts:
            recs, _ = recommend_hybrid(uid, top_n=k, filters={})
            rec_ids = {r["movie_id"] for r in recs}
            evaluated += 1
            if mid in rec_ids:
                hits += 1
    finally:
        with Session(ENGINE) as s:
            for uid, mid, rating in holdouts:
                existing = s.execute(
                    select(AppUserRating).where(AppUserRating.user_id == uid, AppUserRating.movie_id == mid)
                ).scalar_one_or_none()
                if not existing:
                    s.add(AppUserRating(user_id=uid, movie_id=mid, rating=rating))
            s.commit()

    return {"evaluated_users": float(evaluated), "hit_rate_at_k": (hits / evaluated) if evaluated else 0.0}


def admin_metrics() -> Dict:
    with Session(ENGINE) as s:
        users = s.scalar(select(func.count()).select_from(AppUser).where(AppUser.role == "user")) or 0
        ratings = s.scalar(select(func.count()).select_from(AppUserRating)) or 0

        top_genres_rows = s.execute(
            text(
                """
                SELECT g.genre, COUNT(*) AS c
                FROM app_movie_genres g
                JOIN app_user_ratings r ON r.movie_id=g.movie_id
                GROUP BY g.genre
                ORDER BY c DESC
                LIMIT 5
                """
            )
        ).mappings().all()

        issues = []
        no_genre = s.execute(
            text(
                """
                SELECT m.title
                FROM app_movies m
                LEFT JOIN app_movie_genres g ON g.movie_id=m.id
                GROUP BY m.id
                HAVING COUNT(g.genre)=0
                LIMIT 5
                """
            )
        ).mappings().all()
        if no_genre:
            issues.append(f"{len(no_genre)} movies have no genre tags")

        low_data = s.execute(
            text(
                """
                SELECT u.id
                FROM app_users u
                LEFT JOIN app_user_ratings r ON r.user_id=u.id
                WHERE u.role='user'
                GROUP BY u.id
                HAVING COUNT(r.movie_id)<2
                """
            )
        ).mappings().all()
        if low_data:
            issues.append(f"{len(low_data)} users have fewer than 2 ratings (weak ML quality)")

        user_stats_rows = s.execute(
            text(
                """
                SELECT
                    u.username,
                    COUNT(r.movie_id) AS ratings_count,
                    COALESCE(AVG(r.rating), 0) AS avg_rating,
                    MAX(r.updated_at) AS last_activity
                FROM app_users u
                LEFT JOIN app_user_ratings r ON r.user_id = u.id
                WHERE u.role = 'user'
                GROUP BY u.id, u.username
                ORDER BY ratings_count DESC, u.username ASC
                """
            )
        ).mappings().all()

    ev = evaluate_model(k=5)
    return {
        "users": int(users),
        "ratings": int(ratings),
        "top_genres": [(r["genre"], r["c"]) for r in top_genres_rows],
        "issues": issues,
        "evaluated_users": int(ev["evaluated_users"]),
        "hit_rate_at_5": ev["hit_rate_at_k"],
        "user_stats": [
            {
                "username": r["username"],
                "ratings_count": int(r["ratings_count"] or 0),
                "avg_rating": float(r["avg_rating"] or 0.0),
                "last_activity": str(r["last_activity"] or "-"),
            }
            for r in user_stats_rows
        ],
    }


def list_all_users() -> List[str]:
    with Session(ENGINE) as s:
        rows = s.execute(select(AppUser.username).order_by(AppUser.username)).all()
    return [r[0] for r in rows]
