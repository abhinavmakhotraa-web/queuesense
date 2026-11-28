# QueueSense

Wait at home, not in the waiting room. Citizens chat in Hindi, Tamil, English or Hinglish, see a predicted wait and a "Leave now" alert. Clinic staff tap one button per patient.

## Run (Windows: double-click run.bat)
    pip install -r ml/requirements.txt     # once, for the ML model
    python ml/train.py                     # once, creates ml/model.joblib
    python backend/server.py               # open the link it prints

Pages: `/` (citizen + staff tabs), `/poster.html` (QR poster to print).
The backend needs no packages. Without ml/model.joblib it falls back to the simple formula.

## Layout
- `ml/` simulator, training, prediction, retraining demo (LightGBM)
- `agent/` multilingual agent (rule-based now; swap in an LLM later, same chat(body, T) shape)
- `backend/` queue logic, ML call, JSON API, serves web/
- `web/` the frontend

## API used by the page
POST /api/chat, GET /api/mystatus?token=, GET /api/state, POST /api/next, /api/walkin, /api/noshow, /api/venue, /api/seed

## Honest status
ML trained on simulated queues. Data is in memory (resets on restart). Agent is keyword-based. WhatsApp/SMS, database, real pilots are planned.
