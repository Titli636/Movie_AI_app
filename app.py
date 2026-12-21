import logging
import os
import time
from collections import defaultdict
from logging.handlers import RotatingFileHandler

from flask import Flask, flash, redirect, render_template, request, session, url_for

from movie_ai_recommender import (
    add_or_update_rating,
    admin_metrics,
    authenticate_user,
    get_genre_profile,
    get_user_by_id,
    get_user_movies,
    init_db,
    most_liked_genres,
    recommend_hybrid,
    register_user,
    save_feedback,
)

app = Flask(__name__)
secret_key = os.getenv("FLASK_SECRET_KEY", "").strip()
if not secret_key:
    raise RuntimeError("Set FLASK_SECRET_KEY before starting the application.")
app.config["SECRET_KEY"] = secret_key

RATE_LIMIT_WINDOW_SEC = 60
RATE_LIMIT_MAX = 80
rate_tracker = defaultdict(list)


def setup_logging() -> None:
    os.makedirs("logs", exist_ok=True)
    handler = RotatingFileHandler("logs/app.log", maxBytes=400_000, backupCount=3)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    handler.setLevel(logging.INFO)
    app.logger.setLevel(logging.INFO)
    app.logger.addHandler(handler)


@app.before_request
def enforce_rate_limit():
    key = request.remote_addr or "unknown"
    now = time.time()
    history = [t for t in rate_tracker[key] if now - t < RATE_LIMIT_WINDOW_SEC]
    if len(history) >= RATE_LIMIT_MAX:
        return "Too many requests, please retry shortly.", 429
    history.append(now)
    rate_tracker[key] = history


@app.before_request
def require_login_for_protected_routes():
    init_db()
    endpoint = request.endpoint or ""
    public = {"login", "signup", "health", "static"}
    if endpoint in public or endpoint.startswith("static"):
        return
    if not session.get("user_id"):
        return redirect(url_for("login"))


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = authenticate_user(request.form.get("username", ""), request.form.get("password", ""))
        if not user:
            flash("Invalid username/password", "error")
            return render_template("login.html")

        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["role"] = user["role"]
        app.logger.info("login user=%s", user["username"])
        return redirect(url_for("index"))

    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        ok, msg = register_user(request.form.get("username", ""), request.form.get("password", ""))
        flash(msg, "success" if ok else "error")
        if ok:
            return redirect(url_for("login"))
    return render_template("signup.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/", methods=["GET", "POST"])
def index():
    user = get_user_by_id(int(session["user_id"]))
    if not user:
        session.clear()
        return redirect(url_for("login"))

    message = ""
    message_type = "info"

    if request.method == "POST":
        if request.form.get("action") == "add_movie":
            title = request.form.get("movie_title", "").strip()
            genres = request.form.get("movie_genres", "")
            rating = request.form.get("movie_rating", "3")
            metadata = {
                "year": request.form.get("movie_year", "").strip() or None,
                "language": request.form.get("movie_language", "").strip() or None,
                "runtime_min": request.form.get("movie_runtime", "").strip() or None,
                "family_safe": request.form.get("movie_family_safe", ""),
                "mood": request.form.get("movie_mood", "").strip() or None,
            }
            ok, msg = add_or_update_rating(user["id"], title, [g.strip() for g in genres.split(",")], float(rating), metadata)
            message = msg
            message_type = "success" if ok else "error"

        if request.form.get("action") == "feedback":
            movie_id = int(request.form.get("movie_id", "0"))
            fb = request.form.get("feedback", "")
            save_feedback(user["id"], movie_id, fb)
            message = "Feedback saved."
            message_type = "success"

    filters = {
        "search": request.values.get("search", ""),
        "language": request.values.get("language", ""),
        "mood": request.values.get("mood", ""),
        "year_min": request.values.get("year_min", ""),
        "runtime_max": request.values.get("runtime_max", ""),
        "family_safe": request.values.get("family_safe", ""),
        "preferred_genres": request.values.get("preferred_genres", ""),
    }

    movies = get_user_movies(user["id"])
    profile = get_genre_profile(user["id"])
    top_genres = most_liked_genres(profile, top_n=5)

    recs, reason = recommend_hybrid(user["id"], top_n=8, filters=filters)

    reason_map = {
        "cold_start": "Cold-start mode: add more ratings for stronger personalization.",
        "single_user": "Need more users in dataset.",
        "no_similar_users": "No similar users found yet.",
        "no_unseen_movies": "No unseen movies available for your current filters.",
        "rewatch": "No new match found with current filters. Showing your best rewatch options.",
        "ok": "",
    }

    return render_template(
        "index.html",
        username=user["username"],
        role=user["role"],
        movies=movies,
        top_genres=top_genres,
        recommendations=recs,
        rec_reason=reason_map.get(reason, ""),
        message=message,
        message_type=message_type,
        filters=filters,
        is_cold_start=(len(movies) < 3),
    )


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return "Forbidden", 403
    metrics = admin_metrics()
    return render_template("admin.html", metrics=metrics)


if __name__ == "__main__":
    setup_logging()
    init_db()
    port = int(os.getenv("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=os.getenv("FLASK_DEBUG", "0") == "1")
