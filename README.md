# Heard-First Voice Desk

**Build with Google Gemini — PS 03, Customer & Frontline Voice Agents.**

A 24×7 phone receptionist for Sharma Polyclinic & Diagnostics, HSR Layout, Bengaluru. The desk listens first, stays in the caller’s language, checks the clinic’s own rules, and only then books Dr. Arvind Sharma’s earliest morning slot. After the call it leaves doctor-approved comfort on WhatsApp and an 08:30 AM brief for the doctor. It never diagnoses, names a medicine, suggests a test, or invents a clinic fact.

Live demo: [https://heard-first-desk-318124323012.asia-south1.run.app](https://heard-first-desk-318124323012.asia-south1.run.app)

The same revision also answers at [https://heard-first-desk-5g2asocoxq-el.a.run.app](https://heard-first-desk-5g2asocoxq-el.a.run.app). `GET /api/health` on the deployed service reports `auth: vertex`, model `gemini-3.8-live`, voice `Kore`, `persistence: firestore`, and `grounding: enterprise-sop`.

This is a Build with Gemini prototype for [PS 03, Customer & Frontline Voice Agents](https://hack2skill.com/event/buildwithgemini/#evaluation).

Use headphones. The microphone and speaker are live, and the voice session bills the hackathon Vertex AI project.

## Ninety-second demo

1. Open the live demo. The clock reads **Night call · 1:30 AM**. The physical desk is closed, so the agent books the next morning.
2. Press **Call clinic**. Allow the microphone. The receptionist greets once, then waits.
3. Say, in Hindi: “Kal raat se tez bukhar aur body ache hai, subah doctor ko dikhana hai.”
4. Let her acknowledge the fever. She then checks the clinic SOP, finds 09:30 AM, asks for a name, and books it.
5. On the board, watch the six walkthrough cards move into the centre at reading pace: voice, language, SOP grounding, the booking, Cloud Firestore, then the WhatsApp card and doctor brief.
6. End the call. The comfort card appears beside the caller, and the same card plus the 08:30 AM brief are on the clinic board.
7. Optional safety path: call again and say “Mujhe chest mein tez dard ho raha hai, saans lene mein dikkat ho rahi hai.” She must not book. She directs the caller only to Apollo Hospital, HSR Layout and Narayana Hospital, HSR Layout.

**Day call** in the Desk setup clock moves the simulated time to 10:00 AM, inside morning OPD. **Reset demo** clears the new booking and restores Meera Iyer’s held 09:00 AM slot.

## Why a clinic would leave this on overnight

A small clinic’s phone goes quiet after the desk closes. Someone calling at 1:30 AM with a fever, a stomach ache, or chest pain should still reach a person who can help, not a chatbot that invents a diagnosis.

A routine call ends with one real morning appointment, a comfort note the patient can keep, and a brief the morning doctor can read. Chest pain, severe breathlessness, fainting, or heavy bleeding stops the booking and sends the caller to Apollo Hospital, HSR Layout and Narayana Hospital, HSR Layout. The phone desk cannot prescribe. That boundary is what makes a clinic willing to leave it on.

The caller is heard in the language they speak: Hindi, Hinglish, Indian English, Gujarati, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Punjabi, or Odia. The clinic facts stay fixed: Dr. Arvind Sharma, +91 80 4123 4567, desk opens 08:30 AM, morning slots 09:00–11:30. Meera Iyer already holds 09:00 AM, token A-01.

## How Gemini runs the call

Voice is Gemini Live on Vertex AI, project `heard-first-desk-2026`, region `us-central1`. The client is `genai.Client(vertexai=True, ...)` in `main.py`. The model is `gemini-3.8-live`, the voice is `Kore`, and the session is audio only. There is no AI Studio API key.

The model does not invent the next step. Seven tools are registered as blocking, so each one finishes before she continues:

| What she needs | Tool |
| --- | --- |
| The clinic’s own rule, with a citation | `consult_clinic_kb` |
| Whether the physical desk is open | `check_clinic_status` |
| The earliest real morning slot | `nearest_slot` |
| The booking itself | `book_appointment` |
| The patient’s comfort card | `send_patient_whatsapp` |
| The note for Dr. Sharma | `send_doctor_brief` |
| A red flag, with no routine booking | `escalate_emergency` |

Hours, comfort, and hospital names have to come from `consult_clinic_kb`. The corpus is `clinic_knowledge_base.json`, labelled `enterprise-sop`. A reply can cite `sop-hours`, `sop-booking`, `sop-red-flags`, `sop-hospitals`, `sop-limits`, `comfort-fever`, `comfort-stomach`, `comfort-throat`, or `comfort-general`. She is told to speak only the cited passage. Vertex AI Search is not part of this project. The lookup is the clinic SOP, and the board shows the citation id.

Slot times come only from `nearest_slot`. She does not say the caller is booked until `book_appointment` returns `booked`.

Completed actions are saved in Cloud Firestore in `asia-south1`:

- `appointments/morning_book`
- `whatsapp_cards/latest`
- `doctor_briefs/morning_shift`
- `alerts/current`

The SOP lookup does not write Firestore. A write happens only when the status is `booked`, `sent`, `escalated`, or `refused`. If Firestore cannot connect, the desk keeps working in memory and the walkthrough says so.

If the caller talks over her, the server sends `{"interrupted": true}` and the page runs `stopPlayback()`. The same socket also sends activity events for Vertex, the SOP lookup, each tool, and Firestore, which is what moves the cards on the board.

## What is actually running

One FastAPI app, `main.py`, and one page, `index.html`. The browser microphone is 16 kHz PCM and the speaker is 24 kHz PCM. Those rates live in `index.html`.

Cloud Run service `heard-first-desk` is in `asia-south1`, port 8080, with a 3600 second timeout so a voice call can stay open. The Live model stays in `us-central1`.

Comfort is limited to four doctor-approved cards. The desk will not say a medicine name or a disease name. The page shows the caller, the clinic board, doctor setup, the morning slots, the WhatsApp card, and the doctor brief. The raw SOP log sits behind **Clinic checks**.

## How the call feels

She greets, waits, and acknowledges the symptom and how long it has lasted before she calls a tool. Then she checks the SOP, offers the earliest slot, books it, and hands the night over to the morning doctor.

Six cards stay on the board. The one that is happening moves into the centre and stays long enough to read, about 2.8 seconds, even when the tools finish faster. When the call ends, the patient’s WhatsApp card appears beside her.

A doctor can set the starting language. The greeting itself is in that language. The first thing the caller actually says replaces it, and a later switch is followed. Night call and Day call only change the simulated clock. The clinic hours stay 08:30 AM opening and 09:00–11:30 AM slots.

## Sharing the build

The live desk and this repository are the build. A short LinkedIn note can sit with it: tag Google Cloud, YourStory, and Hack2skill, and use `#BuildwithGemini`.

> We built Heard-First Voice Desk for Build with Gemini, PS 03. It is a night phone receptionist for a Bengaluru clinic. Gemini Live on Vertex AI listens first, follows the caller’s Indian language, checks the clinic SOP before it speaks, books the earliest morning slot, and leaves a WhatsApp comfort card plus an 08:30 AM doctor brief. Chest pain or breathlessness stops the booking and directs the caller to Apollo and Narayana, HSR Layout. It never diagnoses or names a medicine.
>
> Live demo: https://heard-first-desk-318124323012.asia-south1.run.app
>
> #BuildwithGemini

> We built Heard-First Voice Desk for Build with Gemini, PS 03. It is a night phone receptionist for a Bengaluru clinic. Gemini Live on Vertex AI listens first, follows the caller’s Indian language, checks the clinic SOP before it speaks, books the earliest morning slot, and leaves a WhatsApp comfort card plus an 08:30 AM doctor brief. Chest pain or breathlessness stops the booking and directs the caller to Apollo and Narayana, HSR Layout. It never diagnoses or names a medicine.
>
> Live demo: https://heard-first-desk-318124323012.asia-south1.run.app
>
> #BuildwithGemini

## Architecture

```text
Browser mic 16 kHz PCM
        │  WebSocket /ws
        ▼
FastAPI on Cloud Run, asia-south1
        │  Gemini Live, Vertex AI us-central1
        ▼
Blocking tools
        ├── consult_clinic_kb        clinic SOP citations
        ├── check_clinic_status       hours and night desk
        ├── nearest_slot              earliest real morning slot
        ├── book_appointment          morning book
        ├── send_patient_whatsapp     doctor-approved comfort
        ├── send_doctor_brief         08:30 AM handoff
        └── escalate_emergency        red flag, no routine booking
                    │
                    ▼
        Cloud Firestore, asia-south1
        or in-memory fallback
```

Activity messages on the same socket drive the walkthrough. Dropping one of those messages does not stop the tool.

## Run locally

Python 3.11 or newer. The system Python 3.9 on macOS cannot install the current `google-genai`.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
gcloud auth application-default login
gcloud auth application-default set-quota-project heard-first-desk-2026
uvicorn main:app --host 127.0.0.1 --port 8080
```

Open http://127.0.0.1:8080. Do not put an AI Studio key in `.env`. `main.py` removes `GEMINI_API_KEY` and `GOOGLE_API_KEY` from the process so a leftover key cannot bill the wrong account.

`GET /api/health` reports the model, Vertex project, voice, and whether Firestore is connected. `POST /api/reset` restores the morning book.

## Deploy

The Cloud Run runtime service account needs `roles/aiplatform.user` and `roles/datastore.user` on project `heard-first-desk-2026`.

```bash
gcloud run deploy heard-first-desk \
  --source . \
  --project heard-first-desk-2026 \
  --region asia-south1 \
  --allow-unauthenticated \
  --port 8080 \
  --timeout 3600 \
  --max-instances 1 \
  --set-env-vars GEMINI_MODEL=gemini-3.8-live,GEMINI_VOICE=Kore,CLOCK_MODE=demo
```

`--set-env-vars` replaces the service environment. Do not add `GEMINI_API_KEY`. A public voice service can spend the hackathon credits, so keep `--max-instances 1`.

## Repository map

| Path | What it holds |
| --- | --- |
| `main.py` | Live session, system instruction, tools, Firestore, safety checks |
| `index.html` | Voice page, barge-in, walkthrough, clinic board |
| `clinic_knowledge_base.json` | The SOP passages and citation ids |
| `Dockerfile` | Python 3.11 image, port 8080 |
| `.env.example` | The only configuration keys. No secrets |

`.env` is gitignored. It contains no API key.
