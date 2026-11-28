from pathlib import Path
import joblib
import pandas as pd
from simulate import FEATURES

_model = joblib.load(Path(__file__).parent / "model.joblib")


def predict_wait(hour, weekday, queue_length, counters, priority_share, recent_service_time):
    row = pd.DataFrame([[hour, weekday, queue_length, counters, priority_share, recent_service_time]], columns=FEATURES)
    return max(0, round(float(_model.predict(row)[0])))


if __name__ == "__main__":
    print(predict_wait(13, 0, 12, 2, 0.2, 7.0), "minutes (Monday 1 PM)")
    print(predict_wait(10, 6, 12, 2, 0.2, 5.0), "minutes (Sunday 10 AM)")
