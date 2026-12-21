from movie_ai_recommender import evaluate_model, init_db


def main() -> None:
    init_db()
    metrics = evaluate_model(k=5)
    print("=== Recommendation Evaluation ===")
    print(f"Evaluated users: {int(metrics['evaluated_users'])}")
    print(f"Hit Rate@5: {metrics['hit_rate_at_k']:.2f}")
    if not metrics["evaluated_users"]:
        print("Add at least two rated movies for one or more users before evaluating.")


if __name__ == "__main__":
    main()
