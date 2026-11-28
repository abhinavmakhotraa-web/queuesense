from pathlib import Path
import joblib, pandas as pd
from lightgbm import LGBMRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split
from simulate import make_data, FEATURES

HERE = Path(__file__).parent
base = make_data()
venue = make_data(n=600, seed=7)
venue["actual_wait"] = (venue["actual_wait"] * 1.3).round(1)   # a slower clinic
venue_train, venue_test = train_test_split(venue, test_size=0.2, random_state=1)
old_mae = mean_absolute_error(venue_test["actual_wait"], joblib.load(HERE / "model.joblib").predict(venue_test[FEATURES]))
combined = pd.concat([base] + [venue_train] * 5, ignore_index=True)
new = LGBMRegressor(n_estimators=300, learning_rate=0.05, num_leaves=31, random_state=42, verbose=-1)
new.fit(combined[FEATURES], combined["actual_wait"])
new_mae = mean_absolute_error(venue_test["actual_wait"], new.predict(venue_test[FEATURES]))
print(f"Old model error on this clinic:  {old_mae:.2f} minutes")
print(f"After retraining on clinic data: {new_mae:.2f} minutes")
print(f"Improvement: {(old_mae - new_mae) / old_mae * 100:.0f}%")
joblib.dump(new, HERE / "model_venue.joblib"); print("Saved model_venue.joblib")
