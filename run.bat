@echo off
cd /d "%~dp0"
if not exist ml\model.joblib (
  echo Training the ML model for the first time...
  pushd ml
  python train.py
  popd
)
python backend\server.py
pause
