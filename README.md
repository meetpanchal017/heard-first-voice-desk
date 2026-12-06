# Heard-First Voice Desk

**Build with Google Gemini — PS 03, Customer & Frontline Voice Agents.**

A 24×7 phone receptionist for Sharma Polyclinic & Diagnostics, HSR Layout, Bengaluru. The desk listens first, stays in the caller’s language, checks the clinic’s own rules, and only then books Dr. Arvind Sharma’s earliest morning slot. After the call it leaves doctor-approved comfort on WhatsApp and an 08:30 AM brief for the doctor. It never diagnoses, names a medicine, suggests a test, or invents a clinic fact.

Live demo: [https://heard-first-desk-318124323012.asia-south1.run.app](https://heard-first-desk-318124323012.asia-south1.run.app)

The same revision also answers at [https://heard-first-desk-5g2asocoxq-el.a.run.app](https://heard-first-desk-5g2asocoxq-el.a.run.app). `GET /api/health` on the deployed service reports `auth: vertex`, model `gemini-3.8-live`, voice `Kore`, `persistence: firestore`, and `grounding: enterprise-sop`.

Evaluation rubric: [Build with Gemini — Evaluation](https://hack2skill.com/event/buildwithgemini/#evaluation)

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

## How this maps to the evaluation

Prototypes are scored on five weighted criteria. This section is the evidence a reviewer, including an automated reviewer, can check in the repository.

### 1. Use case and business impact — 20%+

The problem is a real frontline one. A small clinic’s phone is unanswered after the desk closes, and a night caller with fever, stomach pain, or a red flag should not get a chatbot that invents a diagnosis.

What a clinic would actually adopt:

- The caller is heard in the language they speak, including Hindi, Hinglish, Indian English, Gujarati, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Punjabi, and Odia.
- A routine call ends with one real morning appointment, a comfort note the patient can keep, and a brief the morning doctor can read.
- Chest pain, severe breathlessness, fainting, or heavy bleeding stops the booking and sends the caller to two named 24×7 emergency departments.
- The phone desk cannot prescribe. That boundary is what makes a clinic willing to leave it on overnight.

The clinic facts are fixed and sourced: Dr. Arvind Sharma, +91 80 4123 4567, desk opens 08:30 AM, morning slots 09:00–11:30. 09:00 AM is already held by Meera Iyer, token A-01.

### 2. Gemini Enterprise capability — 25%+

Voice is Gemini Live on Vertex AI, not an AI Studio API key.

| Capability | Where it is |
| --- | --- |
| Vertex AI client | `genai.Client(vertexai=True, project="heard-first-desk-2026", location="us-central1")` in `main.py` |
| Live model and voice | `gemini-3.8-live`, prebuilt voice `Kore`, audio-only responses |
| Agentic tool use | Seven tools, every one `behavior: BLOCKING`, executed before the model continues |
| Enterprise SOP grounding | `consult_clinic_kb` searches `clinic_knowledge_base.json` and returns citation ids |
| Real backend action | `book_appointment` writes the morning book |
| Human handoff | `send_doctor_brief` for routine visits; `escalate_emergency` for red flags |
| Memory of the action | Cloud Firestore in `asia-south1`, with an in-memory fallback if Firestore is unreachable |
| Interruption | Server message `{"interrupted": true}` and `stopPlayback()` in `index.html` |
| Visible work | WebSocket activity events for Vertex, grounding, each tool, and Firestore |

The agent cannot answer hours, comfort, or hospital names from its own memory. The system instruction requires `consult_clinic_kb` first and then allows only the cited passage. Slot times come only from `nearest_slot`. A booking is spoken only after `book_appointment` returns `booked`.

Grounding is the clinic’s own SOP corpus, labelled `enterprise-sop`, with these citation ids:

- `sop-hours`, `sop-booking`, `sop-red-flags`, `sop-hospitals`, `sop-limits`
- `comfort-fever`, `comfort-stomach`, `comfort-throat`, `comfort-general`

Vertex AI Search / Discovery Engine is not enabled for this project. The README does not claim that it is. The grounding path is still a real retrieval step with a citation the board can show, and the model is instructed not to speak beyond it.

Firestore collections written only for completed actions:

- `appointments/morning_book`
- `whatsapp_cards/latest`
- `doctor_briefs/morning_shift`
- `alerts/current`

`consult_clinic_kb` does not write Firestore. Writes happen only when status is `booked`, `sent`, `escalated`, or `refused`.

### 3. Product quality and execution — 25%+

- One FastAPI application, `main.py`, and one page, `index.html`. No separate frontend build.
- Browser microphone is 16 kHz 16-bit PCM. Speaker output is 24 kHz 16-bit PCM. Those rates are constants in `index.html` and are not configurable from the page.
- Cloud Run service `heard-first-desk` in `asia-south1`, port 8080, request timeout 3600 seconds, so a live voice socket can stay open. The Live model remains in `us-central1`.
- If Firestore cannot connect, the desk keeps working in process memory and the walkthrough says so. It does not present a failed save as a success.
- Comfort text is limited to four doctor-approved cards. Banned words include medicine names and disease names such as paracetamol, ibuprofen, antibiotic, dengue, and typhoid.
- The page is the product: patient column, clinic board, doctor setup, morning slots, WhatsApp card, and doctor brief. The raw SOP log is behind **Clinic checks** so the board stays readable.

### 4. Innovation and presentation — 20%+

The desk is heard-first. It greets, waits, acknowledges the symptom and duration, and does not call a tool during that acknowledgement. Only then does it ground, check hours, offer the earliest slot, book, and hand off.

The judge-facing walkthrough is not a flat log. Six responsibility cards stay visible, and the current action moves into the centre for about 2.8 seconds. Fast tool bursts queue instead of flashing past. When the call ends, the patient’s WhatsApp card appears in the caller column.

A doctor can set the starting language. The first thing the caller actually says replaces that starting language, and a later switch is followed. Night call and Day call are a demo clock, not a change to the clinic’s real hours. Those hours stay 08:30 AM opening and 09:00–11:30 AM slots.

### 5. User-generated content — 10%+

This criterion scores a public post about the build, with reach and engagement. The repository is the technical evidence. Publishing the post is a separate action on LinkedIn, tagging Google Cloud, YourStory, and Hack2skill, with `#BuildwithGemini`.

A post that matches the prototype:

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

| Path | What a reviewer should read |
| --- | --- |
| `main.py` | Live session, system instruction, tools, Firestore, safety checks |
| `index.html` | Voice page, barge-in, walkthrough, clinic board |
| `clinic_knowledge_base.json` | The SOP passages and citation ids |
| `Dockerfile` | Python 3.11 image, port 8080 |
| `.env.example` | The only configuration keys. No secrets |

`.env` is gitignored. It contains no API key.
