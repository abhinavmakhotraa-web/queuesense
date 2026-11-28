#!/bin/sh
cd "$(dirname "$0")"
[ -f ml/model.joblib ] || (cd ml && python3 train.py)
python3 backend/server.py
