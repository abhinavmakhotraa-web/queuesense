import numpy as np
import pandas as pd

# The model's inputs. The ORDER matters, so never change it later.
FEATURES = ["hour", "weekday", "queue_length", "counters",
            "priority_share", "recent_service_time"]
HOUR_FACTOR = {9: 0.9, 10: 1.0, 11: 1.15, 12: 1.1, 13: 1.25, 14: 1.0, 15: 0.95, 16: 1.0, 17: 0.9}
WEEKDAY_FACTOR = [1.2, 1.0, 0.95, 1.0, 1.05, 1.15, 0.8]  # Mon..Sun


def make_data(n=20000, seed=42):
    rng = np.random.default_rng(seed)
    hour = rng.integers(9, 18, n)
    weekday = rng.integers(0, 7, n)
    counters = rng.integers(1, 5, n)
    queue_length = rng.integers(0, 40, n)
    priority_share = rng.uniform(0, 0.4, n)
    hf = np.array([HOUR_FACTOR[h] for h in hour])
    hf_prev = np.array([HOUR_FACTOR.get(h - 1, 0.9) for h in hour])
    wf = np.array([WEEKDAY_FACTOR[d] for d in weekday])
    true_service = 6.0 * hf * wf * (1 + 0.5 * priority_share)
    recent_service_time = 6.0 * hf_prev * wf * rng.normal(1, 0.12, n)
    wait = queue_length * true_service / (counters ** 0.85)
    wait += np.where(hour == 13, 5, 0)
    wait += rng.normal(0, 3, n)
    wait = np.clip(wait, 0, None)
    return pd.DataFrame({"hour": hour, "weekday": weekday, "queue_length": queue_length,
        "counters": counters, "priority_share": priority_share.round(2),
        "recent_service_time": recent_service_time.round(2), "actual_wait": wait.round(1)})


if __name__ == "__main__":
    df = make_data(); print(df.head()); print(df.describe())
