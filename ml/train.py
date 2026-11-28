from pathlib import Path
import joblib, numpy as np
from lightgbm import LGBMRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split
from simulate import make_data, FEATURES

HERE = Path(__file__).parent
df = make_data()
X, y = df[FEATURES], df["actual_wait"]
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

baseline = X_test["queue_length"] * X_test["recent_service_time"] / X_test["counters"]
baseline_mae = mean_absolute_error(y_test, baseline)
model = LGBMRegressor(n_estimators=300, learning_rate=0.05, num_leaves=31, random_state=42, verbose=-1)
model.fit(X_train, y_train)
ml_mae = mean_absolute_error(y_test, model.predict(X_test))
print(f"Baseline MAE: {baseline_mae:.2f} minutes")
print(f"LightGBM MAE: {ml_mae:.2f} minutes")
print(f"Improvement:  {(baseline_mae - ml_mae) / baseline_mae * 100:.0f}%")
joblib.dump(model, HERE / "model.joblib")
print("Saved model.joblib")

try:  # chart for the judges (optional)
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(11, 4))
    ax[0].bar(["Simple formula", "ML model"], [baseline_mae, ml_mae], color=["#999999", "#1D9E75"])
    ax[0].set_ylabel("Average error (minutes), lower is better"); ax[0].set_title("Wait-time prediction error")
    imp = model.feature_importances_; order = np.argsort(imp)
    ax[1].barh(np.array(FEATURES)[order], imp[order], color="#1D9E75"); ax[1].set_title("What the model pays attention to")
    plt.tight_layout(); plt.savefig(HERE / "results.png", dpi=150); print("Saved results.png")
except Exception as e:
    print("Chart skipped:", e)
