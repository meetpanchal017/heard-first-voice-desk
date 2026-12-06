# Heard-First Voice Desk

The current product, evaluation evidence, and deploy command are in `README.md`. This note is the original build brief.

PS 03 — Customer & Frontline Voice Agents. A 24×7 phone desk for a standalone clinic, modeled on Sharma Polyclinic & Diagnostics, HSR Layout, Bengaluru.

The desk listens first. It acknowledges discomfort, repeats the symptom and how long it has lasted, checks for emergency danger signs, and only then books Dr. Arvind Sharma’s earliest morning slot. Doctor-approved comfort text is read aloud and placed on the patient WhatsApp card. A structured brief is left for the 08:30 AM shift. It does not diagnose, name a medicine, or invent clinic facts.

## Run locally

Python 3.11 or newer is required (`google-genai` 3.x does not install on the macOS system Python 3.9).

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
gcloud auth application-default login
gcloud auth application-default set-quota-project heard-first-desk-2026
uvicorn main:app --host 0.0.0.0 --port 8080
```

Open http://localhost:8080 . Use headphones so the microphone does not pick up the speaker. `POST /api/reset` restores the book: 09:00 AM stays with Meera Iyer, later slots are open, WhatsApp cards, the emergency banner, and tool logs are cleared.

The header clock defaults to a labeled **1:30 AM demo** so the night-call story can be recorded during the day. Switch it to the live IST clock on the dashboard, or set `CLOCK_MODE=live`.

## Voice model

The hackathon brief named `gemini-2.0-flash-exp` with `http_options={"api_version": "v1alpha"}`. Those Live sessions are retired. Voice bills Vertex AI on project `heard-first-desk-2026`, not an AI Studio API key.

- Model: `gemini-3.8-live` (`GEMINI_MODEL`), region `us-central1`
- Client: `genai.Client(vertexai=True, project="heard-first-desk-2026", location="us-central1")`
- SDK: `from google import genai` and `from google.genai import types`

Audio is unchanged: browser mic is 16-bit PCM, 16 kHz, mono, base64 JSON `{"audio":"<b64>"}`, forwarded as `audio/pcm;rate=16000`. Model audio is 16-bit PCM, 24 kHz, mono, same JSON shape. On `server_content.interrupted`, the server sends `{"interrupted": true}` and the page runs `stopPlayback()`, which stops every queued `AudioBufferSourceNode` and sets `nextPlayTime` back to 0.

## Tools

All six tools are registered on `types.LiveConnectConfig` and appended to `CLINIC_STATE["tool_logs"]`:

1. `check_clinic_status()`
2. `nearest_slot()`
3. `book_appointment(patient_name, time_slot, symptoms, duration)`
4. `send_patient_whatsapp(patient_name, time_slot, reason, comfort_category)`
5. `send_doctor_brief(patient_name, time_slot, symptoms, duration, urgency)`
6. `escalate_emergency(patient_name, red_flag_symptom)`

Clinic hours, slots, emergency hospitals, and comfort cards come only from these tool results. Comfort categories are `fever`, `stomach`, `throat`, and `general`. Red-flag language (chest pain, severe breathlessness, fainting, heavy bleeding, including the Hindi phrases in the brief) refuses a routine booking and raises the dashboard alarm. Hospitals named on that path are Apollo Hospital, HSR Layout and Narayana Hospital, HSR Layout.

State is in memory for the demo process. The page polls `GET /api/state` every 1.5s and also refreshes when the call socket sends `{"state_updated": true}`.

## Cloud Run

```bash
gcloud run deploy heard-first-desk \
  --source . \
  --region asia-south1 \
  --port 8080 \
  --timeout 3600 \
  --allow-unauthenticated \
  --set-env-vars GEMINI_MODEL=gemini-3.8-live,GEMINI_VOICE=Kore,CLOCK_MODE=demo
```

Do not set `GEMINI_API_KEY`. Cloud Run authenticates to Vertex with its runtime service account, which needs `roles/aiplatform.user` on `heard-first-desk-2026`. The Live model stays in `us-central1` even though the service runs in `asia-south1`. A public service can spend quota; protect it if the URL is shared.
