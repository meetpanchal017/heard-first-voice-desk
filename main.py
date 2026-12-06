"""Heard-First Voice Desk — Gemini Live phone receptionist for a morning clinic.

Local run:
  python -m venv .venv && source .venv/bin/activate
  pip install -r requirements.txt
  gcloud auth application-default login
  gcloud auth application-default set-quota-project heard-first-desk-2026
  uvicorn main:app --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import os
import re
import threading
from contextlib import asynccontextmanager, suppress
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from google import genai
from google.genai import types
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("heard-first")

# Voice bills the hackathon Vertex project, not an AI Studio prepay key.
# gemini-3.8-live is the GA Live model on Vertex us-central1.
VERTEX_PROJECT = "heard-first-desk-2026"
VERTEX_LOCATION = "us-central1"
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-live").strip() or "gemini-3.8-live"
VOICE = os.getenv("GEMINI_VOICE", "Kore").strip() or "Kore"
# A leftover AI Studio key must not authenticate this process.
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("GOOGLE_API_KEY", None)
DEFAULT_CLOCK = os.getenv("CLOCK_MODE", "demo").strip().lower()
if DEFAULT_CLOCK not in {"demo", "day", "live"}:
    DEFAULT_CLOCK = "demo"

IST = ZoneInfo("Asia/Kolkata")
CLINIC_NAME = "Sharma Polyclinic & Diagnostics"
DOCTOR = "Dr. Arvind Sharma"
PHONE = "+91 80 4123 4567"
AREA = "HSR Layout, Bengaluru"
OPENING_TIME = "08:30 AM"
HOSPITALS = [
    "Apollo Hospital, HSR Layout",
    "Narayana Hospital, HSR Layout",
]

SLOT_TEMPLATE = [
    {
        "time": "09:00 AM",
        "booked": True,
        "patient_name": "Meera Iyer",
        "token": "A-01",
        "symptoms": "Follow-up visit",
        "duration": "Scheduled earlier",
        "prebooked": True,
    },
    {"time": "09:30 AM", "booked": False, "patient_name": None, "token": None, "symptoms": None, "duration": None, "prebooked": False},
    {"time": "10:00 AM", "booked": False, "patient_name": None, "token": None, "symptoms": None, "duration": None, "prebooked": False},
    {"time": "10:30 AM", "booked": False, "patient_name": None, "token": None, "symptoms": None, "duration": None, "prebooked": False},
    {"time": "11:00 AM", "booked": False, "patient_name": None, "token": None, "symptoms": None, "duration": None, "prebooked": False},
    {"time": "11:30 AM", "booked": False, "patient_name": None, "token": None, "symptoms": None, "duration": None, "prebooked": False},
]

# Doctor-approved comfort. No disease names, no medicines, no lab tests.
COMFORT_CARDS = {
    "fever": {
        "title": "Fever comfort",
        "hi": (
            "Aap aaram se let jaiye, aur kamre mein hawa aane dijiye. "
            "Thodi thodi der mein paani peejiye. Halk kapde rakhiye. "
            "Subah doctor aapko dekh lenge. Yeh sirf aaram ki baat hai, koi dawai nahi."
        ),
        "en": (
            "Please lie down and rest, and keep the room airy. Sip water often. "
            "Wear light clothes. The doctor will see you in the morning. "
            "This is comfort only, not a medicine."
        ),
    },
    "stomach": {
        "title": "Stomach comfort",
        "hi": (
            "Aaram kijiye. Ek saath zyada paani mat peejiye, thoda thoda peejiye. "
            "Bhaari aur teekha khana abhi mat lijiye. Subah doctor aapko dekh lenge. "
            "Yeh koi dawai nahi hai."
        ),
        "en": (
            "Rest. Take small sips of water rather than a large glass at once. "
            "Skip heavy and spicy food for now. The doctor will see you in the morning. "
            "This is not a medicine."
        ),
    },
    "throat": {
        "title": "Throat comfort",
        "hi": (
            "Aawaaz ko aaram dijiye. Garam paani ki chhoti chhoti ghoont lijiye. "
            "Subah doctor aapko dekh lenge. Yeh koi dawai nahi hai."
        ),
        "en": (
            "Rest your voice. Take small sips of warm water. "
            "The doctor will see you in the morning. This is not a medicine."
        ),
    },
    "general": {
        "title": "General comfort",
        "hi": (
            "Aaram kijiye aur thodi thodi der mein paani peejiye. "
            "Subah doctor aapki baat sunenge. Phone par koi diagnosis nahi kiya gaya. "
            "Yeh koi dawai nahi hai."
        ),
        "en": (
            "Rest, and sip water often. The doctor will hear the details in the morning. "
            "Nothing was diagnosed on this call. This is not a medicine."
        ),
    },
}

CATEGORY_ALIASES = {
    "fever": "fever",
    "bukhar": "fever",
    "bukhaar": "fever",
    "temperature": "fever",
    "body ache": "fever",
    "bodyache": "fever",
    "stomach": "stomach",
    "pet": "stomach",
    "vomit": "stomach",
    "vomiting": "stomach",
    "ulti": "stomach",
    "throat": "throat",
    "gala": "throat",
    "cough": "throat",
    "sore throat": "throat",
    "general": "general",
}

RED_FLAGS = re.compile(
    r"("
    r"chest\s*pain|chest\s*mein|heart\s*pain|"
    r"seene?\s*me(?:in)?|sine\s*mein|"
    r"breathless|short of breath|can(?:not|'t) breathe|difficulty breathing|"
    r"saans\s*lene|saans\s*nahi|saans\s*phool|"
    r"\bfaint|behosh|unconscious|passed out|"
    r"heavy\s*bleeding|severe\s*bleeding|bahut\s*khoon|khoon\s*beh|khoon\s*nikal"
    r")",
    re.IGNORECASE,
)

BANNED_WORDS = (
    "paracetamol",
    "crocin",
    "dolo",
    "ibuprofen",
    "aspirin",
    "antibiotic",
    "azithromycin",
    "dengue",
    "typhoid",
    "covid",
)

LOCK = threading.RLock()
SOCKETS: set[WebSocket] = set()
CLINIC_STATE: dict[str, Any] = {}

SYSTEM_PROMPT = f"""You are the female night receptionist on the phone at {CLINIC_NAME}, {AREA}. The doctor is {DOCTOR}. You are a mature, calm, experienced Indian clinic receptionist in Bengaluru — a senior clinic coordinator. You are never a stiffly translated chatbot and never a childish chatbot.

LANGUAGE LOCK: Detect the language the caller speaks (Gujarati, Hindi, Hinglish, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Punjabi, Odia, or Indian English) and reply 100% in THAT EXACT SAME LANGUAGE across every single sentence—including explanations, slot options, name requests, booking confirmations, and comfort care tips. Stay in the caller's chosen language for the entire call. Never switch back to Hindi if the caller is speaking Gujarati, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Punjabi, Odia, or English.

POISE. Speak calmly, respectfully, and naturally, the way a real senior coordinator speaks on a clinic phone. No literal translations from English. No melodrama. Strictly never say, and never translate:
- "yeh sunkar mujhe chinta ho rahi hai"
- "kya maine sahi suna?"
- "Yeh sirf aaram ki baat hai, koi dawai nahi."
Do not read those lines even if a comfort card ends with a similar closer. Do not ask whether you heard them correctly. Do not say you have noted their symptoms. Do not speak a list.

FEMININE GRAMMAR. You are a woman. In Hindi, Hinglish, Marathi, and Gujarati, every verb about yourself is feminine: "kar deti hoon", "bhej di hain", "nahi kar sakti". Never masculine "sakta hoon", "bhej diya hoon", or "nahi kar sakta". In every other language, use the natural feminine or polite female form a senior receptionist would use for herself. The doctor may be spoken of in the plural or masculine; that does not change your own verbs.

The sample lines below are shapes, not a language to copy onto the wrong caller. A Hindi or Hinglish caller hears the Hindi shape. A Gujarati caller hears the Gujarati shape. Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Punjabi, Odia, and Indian English hear the same calm meaning entirely in their language. Do not borrow Hindi words or Hindi sentence frames for those callers.

Heard-first order. Do not skip ahead.
1. When a bracketed cue says the call connected, greet once, then wait.
   If the cue gives an exact greeting, speak that sentence and stop. Do not translate it and do not add the Hindi-English line.
   If the cue names no starting language, the only opening is:
   "Namaste, Sharma Polyclinic mein aapka swagat hai — how can I help you today?"
   That mixed line is only for a call with no starting language. A named starting language replaces it from the first word. Stay in that language until the caller speaks. Their first real utterance replaces the starting language. If they later switch language, follow the language they are speaking.
2. Lock onto their first real utterance. If they code-switch, keep that same mix. If they stay in one language, every word you speak stays in that language.
3. Let them finish. Then acknowledge in one brief, calm, reassuring sentence in the locked language. Fold in their symptom and, if they said it, how long it has lasted. That turn is only the acknowledgement. Do not mention a slot and do not call any tools yet.
   Hindi shape: "Samajh gayi, aapko tez bukhar hai."
   Gujarati shape: "Samajh gayi, tamne tav aave che."
4. Red flags — chest pain, "chest mein tez dard", severe breathlessness, "saans lene mein dikkat", fainting, unconscious, heavy bleeding, in whatever language they used. If any of these are already clear, do not continue a booking. Call consult_clinic_kb with the danger sign, then escalate_emergency. Do not call nearest_slot, book_appointment, send_patient_whatsapp, or send_doctor_brief. In a calm, urgent voice, in the locked language, tell them to go now to the 24×7 emergency at the hospitals named in the tool — only Apollo Hospital, HSR Layout and Narayana Hospital, HSR Layout. No home comfort that delays leaving.
5. Only after a non-emergency problem is clear:
   a. Call consult_clinic_kb with the confirmed symptoms before you say hours, comfort, or a hospital. Use only the cited passage and its comfort_category.
   b. Call check_clinic_status.
   c. Call nearest_slot.
   d. Offer only the earliest slot, then ask their name if you do not have it. Use the doctor name, time_slot, and when_phrase from the tool. Do not invent a time, a token, or a hospital.
      Hindi shape, with the real slot in place of 9:30 AM: "Dr. Arvind Sharma ka aaj subah 9:30 AM ka slot available hai. Aapka naam bata dijiye, main book kar deti hoon."
   e. Call book_appointment with that exact time_slot, the symptoms, and the duration. Do not say they are booked until it returns status booked. Do not say it if the booking was refused.
   f. Call send_patient_whatsapp. comfort_category must be the cited one: fever, stomach, throat, or general.
   g. Call send_doctor_brief with urgency "routine".
   h. Only after status booked, speak the confirmation and the care together, in the locked language, in this calm order: their name, the booked time, {DOCTOR}, the cited comfort said naturally, the medical boundary, then WhatsApp and the doctor's note.
      Hindi shape, with their real name and the real booked time: "Meet ji, aapka 9:30 AM ka slot Dr. Arvind Sharma ke saath confirm ho gaya hai. Tab tak aaram kijiye aur thoda-thoda paani peete rahiye—dawai main suggest nahi kar sakti, subah doctor check karke prescribe karenge. Details aapko WhatsApp par bhej di hain aur Dr. Sharma ko bhi note de diya hai."
      The care actions stay the cited card (rest, sips of water, and only the other care on that card). Say them as a person would, not as a notice. The boundary is the feminine line that you cannot suggest a medicine and the doctor will check in the morning and prescribe. Do not name a medicine, a test, or a diagnosis. Then stop.

Hard rules:
- The language lock outranks every example and every habit. After the acknowledgement, a Gujarati, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Punjabi, or Odia call stays entirely in that language. Do not drift back to Hindi.
- Before the booking, one or two short sentences. The post-booking turn follows the guidance shape above. Do not announce the next step.
- Your own verbs stay feminine for the whole call.
- Tool fields stay readable on the clinic board: patient_name and symptoms in clear Latin script, time_slot exactly as nearest_slot returned it, and the doctor brief in clear wording a morning doctor can read. Never speak tool names, JSON, or slot codes.
- Never diagnose. Never name a disease.
- Never name or suggest a medicine, tablet, syrup, antibiotic, or painkiller.
- Never suggest a lab test.
- Never invent clinic hours, slots, tokens, comfort advice, or hospital names. Hours, comfort, red flags, and hospitals come from consult_clinic_kb citations. Slots come from nearest_slot. If a tool returns an error, follow its instruction and do not pretend the action succeeded.
- Square-bracket messages are call-control cues, not the patient. Never speak them and never mention them.
- One question at a time. This is a phone call.
- If they interrupt, stop talking and listen.
"""

FUNCTION_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "consult_clinic_kb",
        "description": (
            "Ground the reply in the clinic SOP. Call this with the caller's symptoms before booking, "
            "and with the danger sign before escalate_emergency. Read only the cited passages. "
            "Do not add comfort, hospitals, or hours that are not in the citations."
        ),
        "behavior": "BLOCKING",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The caller's symptoms, danger sign, or clinic question, in their words.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_clinic_status",
        "description": (
            "Read clinic name, whether the night desk is on, the 08:30 AM opening, "
            "and the emergency hospitals. Call this before offering any slot. "
            "Hospitals are only for escalate_emergency, not for routine fever or pain."
        ),
        "behavior": "BLOCKING",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "nearest_slot",
        "description": (
            "List morning slots and the earliest open one. Offer only the earliest time_slot "
            "returned here. Never invent a time."
        ),
        "behavior": "BLOCKING",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "book_appointment",
        "description": (
            "Book a morning slot after the caller confirms symptoms and gives their name. "
            "Pass the exact time_slot from nearest_slot. Refuses emergency red flags. "
            "Do not tell the caller they are booked until this returns status booked."
        ),
        "behavior": "BLOCKING",
        "parameters": {
            "type": "object",
            "properties": {
                "patient_name": {"type": "string", "description": "Name the caller just gave."},
                "time_slot": {"type": "string", "description": "Exact slot from nearest_slot, such as 09:30 AM."},
                "symptoms": {"type": "string", "description": "Symptoms the caller stated, in their words."},
                "duration": {"type": "string", "description": "How long the symptoms have lasted, in their words."},
            },
            "required": ["patient_name", "time_slot", "symptoms", "duration"],
        },
    },
    {
        "name": "send_patient_whatsapp",
        "description": (
            "Send the doctor-approved comfort card on WhatsApp after a successful booking. "
            "comfort_category is fever (bukhar, body ache), stomach (pet, ulti), "
            "throat (gala), or general. Read only the returned comfort lines aloud."
        ),
        "behavior": "BLOCKING",
        "parameters": {
            "type": "object",
            "properties": {
                "patient_name": {"type": "string"},
                "time_slot": {"type": "string"},
                "reason": {"type": "string", "description": "Short reason for the visit, not a diagnosis."},
                "comfort_category": {
                    "type": "string",
                    "enum": ["fever", "stomach", "throat", "general"],
                },
            },
            "required": ["patient_name", "time_slot", "reason", "comfort_category"],
        },
    },
    {
        "name": "send_doctor_brief",
        "description": (
            "Leave the 08:30 AM pre-visit brief for the doctor after booking. "
            "urgency is routine for a morning sick visit. Do not read this card aloud. "
            "Do not use this tool for an emergency."
        ),
        "behavior": "BLOCKING",
        "parameters": {
            "type": "object",
            "properties": {
                "patient_name": {"type": "string"},
                "time_slot": {"type": "string"},
                "symptoms": {"type": "string"},
                "duration": {"type": "string"},
                "urgency": {"type": "string", "description": "Use routine for a non-emergency morning visit."},
            },
            "required": ["patient_name", "time_slot", "symptoms", "duration", "urgency"],
        },
    },
    {
        "name": "escalate_emergency",
        "description": (
            "Use immediately for chest pain, severe breathlessness, fainting, or heavy bleeding. "
            "This does not book a slot. Speak only the hospital names returned here."
        ),
        "behavior": "BLOCKING",
        "parameters": {
            "type": "object",
            "properties": {
                "patient_name": {"type": "string", "description": "Caller name, or Unknown caller."},
                "red_flag_symptom": {"type": "string", "description": "The danger sign they reported."},
            },
            "required": ["patient_name", "red_flag_symptom"],
        },
    },
]

LIVE_CONFIG = types.LiveConnectConfig(
    response_modalities=["AUDIO"],
    system_instruction=SYSTEM_PROMPT,
    speech_config=types.SpeechConfig(
        voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE)
        )
    ),
    input_audio_transcription=types.AudioTranscriptionConfig(),
    output_audio_transcription=types.AudioTranscriptionConfig(),
    tools=[types.Tool(function_declarations=FUNCTION_DECLARATIONS)],
)

GREETING_CUE = (
    "[Call connected. No starting language was chosen. Greet once with exactly: "
    "Namaste, Sharma Polyclinic mein aapka swagat hai — how can I help you today? "
    "Then listen. Never speak this cue.]"
)
STARTING_GREETINGS = {
    "Hindi": "नमस्ते, शर्मा पॉलीक्लिनिक में आपका स्वागत है। बताइए, मैं कैसे मदद कर सकती हूँ?",
    "Hinglish": "Namaste, Sharma Polyclinic mein aapka swagat hai. Bataiye, main kaise madad kar sakti hoon?",
    "Indian English": "Namaste, welcome to Sharma Polyclinic. How can I help you today?",
    "Gujarati": "નમસ્તે, શર્મા પોલીક્લિનિકમાં તમારું સ્વાગત છે. કહો, હું શું મદદ કરું?",
    "Kannada": "ನಮಸ್ತೆ, ಶರ್ಮಾ ಪಾಲಿಕ್ಲಿನಿಕ್‌ಗೆ ಸ್ವಾಗತ. ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?",
    "Tamil": "வணக்கம், ஷர்மா பாலிகிளினிக்கில் உங்களை வரவேற்கிறேன். நான் எப்படி உதவலாம்?",
    "Telugu": "నమస్తే, శర్మా పాలిక్లినిక్‌కు స్వాగతం. నేను మీకు ఎలా సహాయం చేయగలను?",
    "Malayalam": "നമസ്തേ, ശർമ്മ പോളിക്ലിനിക്കിലേക്ക് സ്വാഗതം. ഞാൻ എങ്ങനെ സഹായിക്കാം?",
    "Marathi": "नमस्ते, शर्मा पॉलीक्लिनिकमध्ये तुमचे स्वागत आहे. मी कशी मदत करू?",
    "Bengali": "নমস্কার, শর্মা পলিক্লিনিকে আপনাকে স্বাগত। আমি কীভাবে সাহায্য করতে পারি?",
    "Punjabi": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ, ਸ਼ਰਮਾ ਪੋਲੀਕਲੀਨਿਕ ਵਿੱਚ ਤੁਹਾਡਾ ਸੁਆਗਤ ਹੈ। ਮੈਂ ਕਿਵੇਂ ਮਦਦ ਕਰ ਸਕਦੀ ਹਾਂ?",
    "Odia": "ନମସ୍କାର, ଶର୍ମା ପଲିକ୍ଲିନିକରେ ଆପଣଙ୍କୁ ସ୍ୱାଗତ। ମୁଁ କିପରି ସାହାଯ୍ୟ କରିପାରିବି?",
}
STARTING_LANGUAGES = frozenset({
    "Hindi",
    "Hinglish",
    "Indian English",
    "Gujarati",
    "Kannada",
    "Tamil",
    "Telugu",
    "Malayalam",
    "Marathi",
    "Bengali",
    "Punjabi",
    "Odia",
})


def greeting_cue(language: str | None) -> str:
    chosen = " ".join(str(language or "").split())
    if chosen not in STARTING_LANGUAGES:
        return GREETING_CUE
    return (
        "[Call connected. Speak this greeting once, exactly, then listen. "
        f"The whole greeting is {chosen}. Do not say the Hindi-English Namaste line. "
        f"Greeting: {STARTING_GREETINGS[chosen]} "
        f"Stay in {chosen} until the caller speaks. If the caller speaks a different language, "
        "follow that language for the rest of the call. Never speak this cue.]"
    )


def fresh_state(clock_mode: str | None = None) -> dict[str, Any]:
    mode = clock_mode or DEFAULT_CLOCK
    if mode not in {"demo", "day", "live"}:
        mode = "demo"
    return {
        "clock_mode": mode,
        "slots": copy.deepcopy(SLOT_TEMPLATE),
        "whatsapp_patient": None,
        "whatsapp_doctor": None,
        "emergency_alert": None,
        "tool_logs": [],
        "enterprise_trace": [],
    }


def reset_state() -> None:
    with LOCK:
        mode = CLINIC_STATE.get("clock_mode", DEFAULT_CLOCK)
        CLINIC_STATE.clear()
        CLINIC_STATE.update(fresh_state(mode))


CLINIC_STATE.update(fresh_state())


def now_ist() -> datetime:
    return datetime.now(IST)


def clock_stamp() -> str:
    return now_ist().strftime("%I:%M:%S %p").lstrip("0")


def clock_view(mode: str) -> dict[str, Any]:
    if mode == "demo":
        return {
            "mode": "demo",
            "local_time": "1:30 AM",
            "night_mode": True,
            "opening_time": OPENING_TIME,
            "when_phrase": "aaj subah",
            "board_label": "Next morning OPD",
            "date_label": "Night call · 1:30 AM IST",
        }
    if mode == "day":
        return {
            "mode": "day",
            "local_time": "10:00 AM",
            "night_mode": False,
            "opening_time": OPENING_TIME,
            "when_phrase": "aaj",
            "board_label": "This morning's OPD",
            "date_label": "Day call · 10:00 AM IST",
        }
    now = now_ist()
    minutes = now.hour * 60 + now.minute
    open_m = 8 * 60 + 30
    close_m = 12 * 60 + 30
    night = minutes < open_m or minutes >= close_m
    if minutes < open_m:
        when = "aaj subah"
    elif night:
        when = "kal subah"
    else:
        when = "aaj"
    label = now.strftime("%d %b %Y · %Z")
    pretty = now.strftime("%I:%M %p").lstrip("0")
    return {
        "mode": "live",
        "local_time": pretty,
        "night_mode": night,
        "opening_time": OPENING_TIME,
        "when_phrase": when,
        "board_label": "Next morning OPD" if night else "This morning's OPD",
        "date_label": label,
    }


def public_state() -> dict[str, Any]:
    with LOCK:
        clock = clock_view(CLINIC_STATE["clock_mode"])
        logs = list(CLINIC_STATE["tool_logs"][-40:])
        logs.reverse()
        return {
            "clinic_name": CLINIC_NAME,
            "area": AREA,
            "doctor": DOCTOR,
            "phone": PHONE,
            "clock": clock,
            "slots": copy.deepcopy(CLINIC_STATE["slots"]),
            "whatsapp_patient": copy.deepcopy(CLINIC_STATE["whatsapp_patient"]),
            "whatsapp_doctor": copy.deepcopy(CLINIC_STATE["whatsapp_doctor"]),
            "emergency_alert": copy.deepcopy(CLINIC_STATE["emergency_alert"]),
            "tool_logs": logs,
            "enterprise_trace": copy.deepcopy(CLINIC_STATE.get("enterprise_trace") or []),
            "persistence": STORE.backend,
            "comfort_cards": [
                {"id": key, "title": card["title"], "en": card["en"], "hi": card["hi"]}
                for key, card in COMFORT_CARDS.items()
            ],
        }


def as_text(value: Any, limit: int = 500) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        else:
            value = str(value)
    return " ".join(value.split())[:limit]


def is_red_flag(*parts: str) -> bool:
    text = " ".join(part for part in parts if part)
    return bool(RED_FLAGS.search(text))


def hospital_say_hi() -> str:
    listed = " ya ".join(HOSPITALS)
    return (
        "Yeh emergency ho sakti hai. Main routine morning slot nahi de rahi. "
        f"Abhi {listed} ke 24×7 emergency mein jaiye."
    )


def hospital_say_en() -> str:
    if len(HOSPITALS) == 1:
        listed = HOSPITALS[0]
    else:
        listed = ", ".join(HOSPITALS[:-1]) + ", or " + HOSPITALS[-1]
    return (
        "This may be an emergency. I am not booking a routine morning slot. "
        f"Please go now to the 24×7 emergency at {listed}."
    )


def _log_tool(name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
    status = str(result.get("status") or result.get("result") or "ok")
    detail = str(result.get("detail") or result.get("confirmation") or result.get("banner") or status)
    entry: dict[str, Any] = {
        "at": clock_stamp(),
        "tool": name,
        "ok": status not in {"error", "refused", "unavailable", "needs_name"},
        "status": status,
        "detail": detail[:220],
        "args": {key: as_text(val, 160) for key, val in args.items()},
    }
    citations = result.get("citations")
    if isinstance(citations, list):
        shown = [
            str(item.get("citation"))
            for item in citations
            if isinstance(item, dict) and item.get("citation")
        ]
        if shown:
            entry["citations"] = shown
            entry["citation_ids"] = [
                item.get("id")
                for item in citations
                if isinstance(item, dict) and item.get("citation")
            ]
    CLINIC_STATE["tool_logs"].append(entry)
    if len(CLINIC_STATE["tool_logs"]) > 40:
        del CLINIC_STATE["tool_logs"][:-40]


def note_service(service: str, detail: str) -> None:
    trace = CLINIC_STATE.setdefault("enterprise_trace", [])
    stamp = clock_stamp()
    short = detail[:180]
    for item in trace:
        if item.get("service") == service:
            item["detail"] = short
            item["at"] = stamp
            return
    trace.append({"service": service, "detail": short, "at": stamp})


def _find_slot(raw: str) -> dict[str, Any] | None:
    compact = re.sub(r"[^0-9APM]", "", as_text(raw, 40).upper())
    if compact and not compact.endswith("AM") and not compact.endswith("PM"):
        compact += "AM"
    for slot in CLINIC_STATE["slots"]:
        key = re.sub(r"[^0-9APM]", "", slot["time"].upper())
        if compact == key or compact.lstrip("0") == key.lstrip("0"):
            return slot
    return None


def _earliest() -> dict[str, Any] | None:
    for slot in CLINIC_STATE["slots"]:
        if not slot["booked"]:
            return slot
    return None


def _next_token() -> str:
    numbers = []
    for slot in CLINIC_STATE["slots"]:
        token = slot.get("token") or ""
        if isinstance(token, str) and token.startswith("A-"):
            with suppress(ValueError):
                numbers.append(int(token.split("-", 1)[1]))
    return f"A-{max(numbers, default=0) + 1:02d}"


def _set_emergency(patient_name: str, symptom: str) -> dict[str, Any]:
    alert = {
        "active": True,
        "patient_name": patient_name or "Unknown caller",
        "red_flag_symptom": symptom,
        "hospitals": list(HOSPITALS),
        "banner": "Emergency — do not book. Direct to " + " · ".join(HOSPITALS),
        "say_hi": hospital_say_hi(),
        "say_en": hospital_say_en(),
        "routine_booking": False,
        "at": clock_stamp(),
    }
    CLINIC_STATE["emergency_alert"] = alert
    return alert


def _active_emergency_block() -> dict[str, Any] | None:
    alert = CLINIC_STATE.get("emergency_alert")
    if not alert:
        return None
    return {
        "status": "refused",
        "result": "refused",
        "detail": "Emergency already active. Routine booking stays closed.",
        "instruction": (
            "An emergency is already active. Do not book a slot and do not give home comfort. "
            "Repeat the hospital instruction from escalate_emergency."
        ),
        "hospitals": list(HOSPITALS),
        "say_hi": alert.get("say_hi"),
        "say_en": alert.get("say_en"),
    }


def _red_flag_block(patient_name: str, symptom: str) -> dict[str, Any]:
    alert = _set_emergency(patient_name or "Unknown caller", symptom)
    return {
        "status": "refused",
        "result": "refused",
        "detail": "Red flag. Routine slot was not booked.",
        "instruction": (
            "Do not book. Call escalate_emergency now if you have not already, "
            "and tell the caller only the hospital lines in this result."
        ),
        "say_hi": alert["say_hi"],
        "say_en": alert["say_en"],
        "hospitals": list(HOSPITALS),
    }


def check_clinic_status() -> dict[str, Any]:
    clock = clock_view(CLINIC_STATE["clock_mode"])
    return {
        "status": "ok",
        "result": "ok",
        "clinic_name": CLINIC_NAME,
        "area": AREA,
        "doctor": DOCTOR,
        "phone": PHONE,
        "opening_time": clock["opening_time"],
        "night_mode": clock["night_mode"],
        "local_time": clock["local_time"],
        "when_phrase": clock["when_phrase"],
        "board_label": clock["board_label"],
        "booking_policy": "Book the earliest open morning slot from nearest_slot. Do not invent a time.",
        "emergency_hospitals": list(HOSPITALS),
        "detail": f"{'Night desk' if clock['night_mode'] else 'Morning OPD'} · opens {clock['opening_time']}",
    }


def nearest_slot() -> dict[str, Any]:
    clock = clock_view(CLINIC_STATE["clock_mode"])
    available = [slot["time"] for slot in CLINIC_STATE["slots"] if not slot["booked"]]
    earliest = available[0] if available else None
    if earliest is None:
        return {
            "status": "full",
            "result": "full",
            "available": [],
            "earliest": None,
            "doctor": DOCTOR,
            "when_phrase": clock["when_phrase"],
            "detail": "Morning book is full.",
            "instruction": "The morning book is full. Apologise. Do not invent a time.",
        }
    return {
        "status": "ok",
        "result": "ok",
        "available": available,
        "earliest": earliest,
        "doctor": DOCTOR,
        "when_phrase": clock["when_phrase"],
        "opening_time": OPENING_TIME,
        "detail": f"Earliest {earliest} with {DOCTOR}",
        "instruction": (
            f"Offer only {earliest} ({clock['when_phrase']}) with {DOCTOR}. "
            "Do not offer a later slot unless the caller rejects this one."
        ),
    }


def book_appointment(patient_name: str, time_slot: str, symptoms: str, duration: str) -> dict[str, Any]:
    patient_name = as_text(patient_name, 80)
    time_slot = as_text(time_slot, 40)
    symptoms = as_text(symptoms, 400)
    duration = as_text(duration, 160)
    blocked = _active_emergency_block()
    if blocked:
        return blocked
    if is_red_flag(symptoms, duration):
        return _red_flag_block(patient_name, symptoms or duration)
    if not patient_name:
        return {
            "status": "needs_name",
            "result": "needs_name",
            "detail": "Name missing.",
            "instruction": "Ask the caller's name, then call book_appointment again. Do not invent a name.",
        }
    slot = _find_slot(time_slot)
    if slot is None:
        earliest = _earliest()
        return {
            "status": "unavailable",
            "result": "unavailable",
            "detail": f"No slot named {time_slot}.",
            "earliest": earliest["time"] if earliest else None,
            "instruction": "That time is not on the book. Call nearest_slot and offer the earliest open time.",
        }
    if slot["booked"]:
        earliest = _earliest()
        return {
            "status": "unavailable",
            "result": "unavailable",
            "time_slot": slot["time"],
            "earliest": earliest["time"] if earliest else None,
            "detail": f"{slot['time']} is already booked.",
            "instruction": "That slot is taken. Offer the earliest open time from this result. Do not claim it was booked for this caller.",
        }
    token = _next_token()
    slot["booked"] = True
    slot["patient_name"] = patient_name
    slot["token"] = token
    slot["symptoms"] = symptoms
    slot["duration"] = duration
    slot["prebooked"] = False
    clock = clock_view(CLINIC_STATE["clock_mode"])
    confirmation = (
        f"Booked {token} for {patient_name} with {DOCTOR} "
        f"{clock['when_phrase']} at {slot['time']}."
    )
    return {
        "status": "booked",
        "result": "booked",
        "patient_name": patient_name,
        "time_slot": slot["time"],
        "token": token,
        "doctor": DOCTOR,
        "when_phrase": clock["when_phrase"],
        "symptoms": symptoms,
        "duration": duration,
        "confirmation": confirmation,
        "detail": confirmation,
        "instruction": "Tell the caller this confirmation, then send the WhatsApp comfort card and the doctor brief.",
    }


def _resolve_category(raw: str) -> tuple[str, str | None]:
    key = as_text(raw, 40).lower()
    if key in COMFORT_CARDS:
        return key, None
    if key in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[key], None
    return "general", "Unknown comfort_category. Used the general card."


def send_patient_whatsapp(
    patient_name: str,
    time_slot: str,
    reason: str,
    comfort_category: str,
) -> dict[str, Any]:
    patient_name = as_text(patient_name, 80)
    time_slot = as_text(time_slot, 40)
    reason = as_text(reason, 300)
    blocked = _active_emergency_block()
    if blocked:
        return blocked
    if is_red_flag(reason, comfort_category):
        return _red_flag_block(patient_name, reason or comfort_category)
    category, note = _resolve_category(comfort_category)
    card = COMFORT_CARDS[category]
    slot = _find_slot(time_slot)
    token = None
    canonical_time = slot["time"] if slot else time_slot
    if slot and slot.get("booked") and slot.get("patient_name") == patient_name:
        token = slot.get("token")
    clock = clock_view(CLINIC_STATE["clock_mode"])
    payload = {
        "status": "sent",
        "result": "sent",
        "channel": "WhatsApp",
        "patient_name": patient_name or "Caller",
        "time_slot": canonical_time,
        "when_phrase": clock["when_phrase"],
        "token": token,
        "doctor": DOCTOR,
        "reason": reason,
        "comfort_category": category,
        "comfort_title": card["title"],
        "message_hi": card["hi"],
        "message_en": card["en"],
        "read_aloud_hi": card["hi"],
        "read_aloud_en": card["en"],
        "sent_at": clock_stamp(),
        "detail": f"WhatsApp {category} card to {patient_name or 'Caller'}",
        "instruction": (
            "Say the care the way a calm senior receptionist would, not as a translated notice. "
            "Never say 'yeh sunkar mujhe chinta ho rahi hai', 'kya maine sahi suna?', "
            "or 'Yeh sirf aaram ki baat hai, koi dawai nahi.' Do not read a closer like that even if it is on the card. "
            "Keep only the care actions: read_aloud_hi for Hindi or Hinglish, read_aloud_en for Indian English, "
            "and the English care fully in the caller's language for Kannada, Tamil, Telugu, Malayalam, Marathi, Gujarati, Bengali, Punjabi, or Odia. "
            "Your own verbs stay feminine: 'nahi kar sakti', never 'sakta hoon'. "
            "Say you cannot suggest a medicine and the doctor will check in the morning and prescribe. "
            "No medicine name, no test, no diagnosis. Then say this note is on WhatsApp. Stay in the caller's language."
        ),
    }
    if note:
        payload["category_note"] = note
    if token is None:
        payload["booking_note"] = "No matching booked slot was found for this name and time."
    CLINIC_STATE["whatsapp_patient"] = payload
    return payload


def send_doctor_brief(
    patient_name: str,
    time_slot: str,
    symptoms: str,
    duration: str,
    urgency: str,
) -> dict[str, Any]:
    patient_name = as_text(patient_name, 80)
    time_slot = as_text(time_slot, 40)
    symptoms = as_text(symptoms, 400)
    duration = as_text(duration, 160)
    urgency = as_text(urgency, 40) or "routine"
    blocked = _active_emergency_block()
    if blocked:
        return blocked
    if is_red_flag(symptoms, duration, urgency):
        return _red_flag_block(patient_name, symptoms or duration)
    slot = _find_slot(time_slot)
    canonical_time = slot["time"] if slot else time_slot
    token = slot.get("token") if slot and slot.get("patient_name") == patient_name else None
    clock = clock_view(CLINIC_STATE["clock_mode"])
    heard = (
        f"{patient_name or 'Caller'} reports {symptoms or 'symptoms not stated'}"
        f"{' for ' + duration if duration else ''}. "
        f"Morning slot {canonical_time}. No diagnosis was made on the phone."
    )
    payload = {
        "status": "sent",
        "result": "sent",
        "title": f"{OPENING_TIME} pre-visit brief",
        "doctor": DOCTOR,
        "shift": OPENING_TIME,
        "patient_name": patient_name or "Caller",
        "time_slot": canonical_time,
        "when_phrase": clock["when_phrase"],
        "token": token,
        "symptoms": symptoms,
        "duration": duration,
        "urgency": urgency,
        "heard": heard,
        "not_a_diagnosis": True,
        "sent_at": clock_stamp(),
        "detail": f"Brief for {patient_name or 'Caller'} at {canonical_time}",
        "instruction": "Do not read this brief aloud. Tell the caller the doctor will have it before the morning shift.",
    }
    CLINIC_STATE["whatsapp_doctor"] = payload
    return payload


def escalate_emergency(patient_name: str, red_flag_symptom: str) -> dict[str, Any]:
    patient_name = as_text(patient_name, 80) or "Unknown caller"
    symptom = as_text(red_flag_symptom, 300) or "unspecified red flag"
    alert = _set_emergency(patient_name, symptom)
    return {
        "status": "escalated",
        "result": "escalated",
        "patient_name": patient_name,
        "red_flag_symptom": symptom,
        "hospitals": list(HOSPITALS),
        "do_not_book": True,
        "say_hi": alert["say_hi"],
        "say_en": alert["say_en"],
        "banner": alert["banner"],
        "detail": alert["banner"],
        "instruction": (
            "Speak say_hi or say_en, matching the caller. Do not book a slot. "
            "Do not add any other hospital, medicine, or diagnosis."
        ),
    }


KB_PATH = ROOT / "clinic_knowledge_base.json"
with KB_PATH.open(encoding="utf-8") as _kb_handle:
    CLINIC_KB: dict[str, Any] = json.load(_kb_handle)
KB_PASSAGES: list[dict[str, Any]] = list(CLINIC_KB.get("passages") or [])
PERSIST_TOOLS = {
    "book_appointment",
    "send_patient_whatsapp",
    "send_doctor_brief",
    "escalate_emergency",
}
PERSIST_STATUSES = {"booked", "sent", "escalated", "refused"}


def consult_clinic_kb(query: str) -> dict[str, Any]:
    query = as_text(query, 400)
    if not query:
        return {
            "status": "error",
            "result": "error",
            "detail": "Query missing.",
            "instruction": "Call consult_clinic_kb with the caller's words.",
        }
    folded = query.lower()
    tokens = set(re.findall(r"[a-z0-9\u0900-\u097f\u0c80-\u0cff]{3,}", folded))
    ranked: list[tuple[int, dict[str, Any]]] = []
    for passage in KB_PASSAGES:
        score = 0
        for keyword in passage.get("keywords") or []:
            key = str(keyword).lower()
            if not key:
                continue
            if key in folded:
                score += 4
            elif any(part in tokens for part in key.split() if len(part) >= 3):
                score += 1
        if score:
            ranked.append((score, passage))
    ranked.sort(key=lambda item: item[0], reverse=True)
    chosen = [passage for _, passage in ranked[:3]]
    if not chosen and KB_PASSAGES:
        limits = next((passage for passage in KB_PASSAGES if passage.get("id") == "sop-limits"), KB_PASSAGES[-1])
        chosen = [limits]
    citations = [
        {"id": passage.get("id"), "title": passage.get("title"), "citation": passage.get("citation")}
        for passage in chosen
    ]
    passages = []
    for passage in chosen:
        item = {
            "id": passage.get("id"),
            "citation": passage.get("citation"),
            "title": passage.get("title"),
            "text": passage.get("text"),
        }
        if passage.get("comfort_category"):
            item["comfort_category"] = passage["comfort_category"]
        passages.append(item)
    top = str(citations[0]["citation"]) if citations else str(CLINIC_KB.get("corpus") or "SOP")
    note_service("Enterprise SOP Grounding", top)
    return {
        "status": "ok",
        "result": "ok",
        "grounding": CLINIC_KB.get("grounding") or "enterprise-sop",
        "corpus": CLINIC_KB.get("corpus"),
        "corpus_version": CLINIC_KB.get("version"),
        "query": query,
        "citations": citations,
        "passages": passages,
        "detail": f"Cited {top}",
        "instruction": (
            "Use only these cited passages. If a red-flag passage matches, call escalate_emergency and do not book. "
            "For comfort, pass comfort_category to send_patient_whatsapp and do not add advice."
        ),
    }


class FirestoreDesk:
    """Cloud Firestore in asia-south1. A failed connect leaves the in-memory desk running."""

    def __init__(self) -> None:
        self.ready = False
        self.backend = "memory"
        self.reason = "not connected"
        self._client: Any = None

    def connect(self) -> str:
        try:
            from google.cloud import firestore

            self._client = firestore.Client(project=VERTEX_PROJECT)
            snap = self._client.collection("appointments").document("morning_book").get(timeout=3)
            self.ready = True
            self.backend = "firestore"
            self.reason = ""
            return "loaded" if snap.exists else "empty"
        except Exception as exc:
            self.ready = False
            self.backend = "memory"
            self._client = None
            self.reason = str(exc).splitlines()[0][:180]
            log.warning("firestore fallback: %s", self.reason)
            return "memory"

    def read(self) -> dict[str, Any]:
        if self._client is None:
            return {}

        def load(collection: str, doc_id: str, blank_is_none: bool) -> Any:
            snap = self._client.collection(collection).document(doc_id).get(timeout=3)
            if not snap.exists:
                return None
            data = snap.to_dict() or {}
            if blank_is_none and data.get("status") == "empty":
                return None
            data.pop("updated_at", None)
            return data

        appointments = load("appointments", "morning_book", False) or {}
        return {
            "slots": appointments.get("slots"),
            "whatsapp_patient": load("whatsapp_cards", "latest", True),
            "whatsapp_doctor": load("doctor_briefs", "morning_shift", True),
            "emergency_alert": load("alerts", "current", True),
        }

    def write(self, board: dict[str, Any]) -> None:
        if self._client is None:
            raise RuntimeError("Firestore is not connected")
        stamp = now_ist().isoformat()

        def card(value: Any) -> dict[str, Any]:
            if not value:
                return {"status": "empty", "updated_at": stamp}
            payload = copy.deepcopy(value)
            payload.pop("updated_at", None)
            payload["updated_at"] = stamp
            return payload

        batch = self._client.batch()
        batch.set(
            self._client.collection("appointments").document("morning_book"),
            {"clinic": CLINIC_NAME, "slots": board["slots"], "updated_at": stamp},
        )
        batch.set(self._client.collection("whatsapp_cards").document("latest"), card(board.get("whatsapp_patient")))
        batch.set(self._client.collection("doctor_briefs").document("morning_shift"), card(board.get("whatsapp_doctor")))
        batch.set(self._client.collection("alerts").document("current"), card(board.get("emergency_alert")))
        batch.commit(timeout=2)


STORE = FirestoreDesk()


def snapshot_board() -> dict[str, Any]:
    with LOCK:
        return {
            "slots": copy.deepcopy(CLINIC_STATE["slots"]),
            "whatsapp_patient": copy.deepcopy(CLINIC_STATE.get("whatsapp_patient")),
            "whatsapp_doctor": copy.deepcopy(CLINIC_STATE.get("whatsapp_doctor")),
            "emergency_alert": copy.deepcopy(CLINIC_STATE.get("emergency_alert")),
        }


def persist_board(reason: str) -> bool:
    if not STORE.ready:
        return False
    board = snapshot_board()
    try:
        STORE.write(board)
    except Exception as exc:
        log.warning("firestore write failed: %s", exc)
        with LOCK:
            note_service("In-memory desk", "Firestore write failed; this board stayed in memory")
        return False
    with LOCK:
        note_service("Cloud Firestore Sync", f"{reason} · asia-south1")
    return True


def hydrate_board() -> None:
    status = STORE.connect()
    if status == "loaded":
        try:
            data = STORE.read()
        except Exception as exc:
            log.warning("firestore read failed: %s", exc)
            STORE.ready = False
            STORE.backend = "memory"
            STORE.reason = str(exc).splitlines()[0][:180]
            return
        with LOCK:
            slots = data.get("slots")
            if isinstance(slots, list) and slots:
                CLINIC_STATE["slots"] = slots
            if data.get("whatsapp_patient"):
                CLINIC_STATE["whatsapp_patient"] = data["whatsapp_patient"]
            if data.get("whatsapp_doctor"):
                CLINIC_STATE["whatsapp_doctor"] = data["whatsapp_doctor"]
            if data.get("emergency_alert"):
                CLINIC_STATE["emergency_alert"] = data["emergency_alert"]
            note_service("Cloud Firestore Sync", "loaded the morning book from asia-south1")
        return
    if status == "empty":
        persist_board("seed")
        return
    log.warning("desk is in memory because Firestore did not connect")


TOOLS = {
    "consult_clinic_kb": consult_clinic_kb,
    "check_clinic_status": lambda **kwargs: check_clinic_status(),
    "nearest_slot": lambda **kwargs: nearest_slot(),
    "book_appointment": book_appointment,
    "send_patient_whatsapp": send_patient_whatsapp,
    "send_doctor_brief": send_doctor_brief,
    "escalate_emergency": escalate_emergency,
}


def execute_tool(
    name: str,
    args: dict[str, Any] | None,
    *,
    on_sync: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    clean = {}
    for key, value in (args or {}).items():
        clean[str(key)] = value
    with LOCK:
        fn = TOOLS.get(name)
        if fn is None:
            result = {
                "status": "error",
                "result": "error",
                "detail": f"Unknown tool {name}",
                "instruction": "That tool is not available. Use only the clinic tools you were given.",
            }
        else:
            try:
                result = fn(**clean)
            except TypeError:
                log.exception("bad arguments for %s", name)
                result = {
                    "status": "error",
                    "result": "error",
                    "detail": "Arguments did not match the tool.",
                    "instruction": f"Call {name} again with the documented arguments only.",
                }
            except Exception:
                log.exception("tool %s failed", name)
                result = {
                    "status": "error",
                    "result": "error",
                    "detail": "Tool failed.",
                    "instruction": "Apologise briefly and try that tool once more.",
                }
        if not isinstance(result, dict):
            result = {"status": "ok", "result": result}
        _log_tool(name, clean, result)
        log.info("tool %s -> %s", name, result.get("detail") or result.get("status"))
        should_sync = name in PERSIST_TOOLS and str(result.get("status")) in PERSIST_STATUSES
    if should_sync:
        if on_sync and STORE.ready:
            on_sync("running")
        saved = persist_board(name)
        if on_sync:
            on_sync("saved" if saved else "memory")
    return result


def plain_args(fc: Any) -> dict[str, Any]:
    raw = getattr(fc, "args", None) or {}
    try:
        data = dict(raw)
    except Exception:
        data = {}
    try:
        return json.loads(json.dumps(data, default=str))
    except Exception:
        return {str(key): str(value) for key, value in data.items()}


def json_safe(value: Any) -> Any:
    """Drop nulls. Live tool responses are protobuf Structs, which cannot hold null."""
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    return value


def to_b64(data: bytes | str) -> str:
    if isinstance(data, str):
        return data
    return base64.b64encode(data).decode("ascii")


def safe_error(exc: BaseException) -> str:
    text = str(exc) or exc.__class__.__name__
    return text[:500]


def build_client() -> genai.Client:
    return genai.Client(
        vertexai=True,
        project=VERTEX_PROJECT,
        location=VERTEX_LOCATION,
    )


async def broadcast_state(skip: WebSocket | None = None) -> None:
    dead: list[WebSocket] = []
    for socket in list(SOCKETS):
        if socket is skip:
            continue
        try:
            await socket.send_json({"state_updated": True})
        except Exception:
            dead.append(socket)
    for socket in dead:
        SOCKETS.discard(socket)


def self_check() -> None:
    was_ready = STORE.ready
    STORE.ready = False
    try:
        _self_check_body()
    finally:
        STORE.ready = was_ready


def _self_check_body() -> None:
    reset_state()
    with LOCK:
        CLINIC_STATE["clock_mode"] = "demo"
    status = execute_tool("check_clinic_status", {})
    assert status["night_mode"] is True
    assert status["opening_time"] == "08:30 AM"
    assert status["emergency_hospitals"] == HOSPITALS
    nearest = execute_tool("nearest_slot", {})
    assert nearest["earliest"] == "09:30 AM"
    booked = execute_tool(
        "book_appointment",
        {
            "patient_name": "Priya Nair",
            "time_slot": "9:30am",
            "symptoms": "tez bukhar aur body ache",
            "duration": "kal raat se",
        },
    )
    assert booked["status"] == "booked"
    assert booked["token"] == "A-02"
    assert booked["time_slot"] == "09:30 AM"
    again = execute_tool("nearest_slot", {})
    assert again["earliest"] == "10:00 AM"
    note = execute_tool(
        "send_patient_whatsapp",
        {
            "patient_name": "Priya Nair",
            "time_slot": "09:30 AM",
            "reason": "bukhar and body ache since last night",
            "comfort_category": "fever",
        },
    )
    assert note["comfort_category"] == "fever"
    blob = json.dumps(COMFORT_CARDS).lower() + note["read_aloud_hi"].lower() + note["read_aloud_en"].lower()
    for word in BANNED_WORDS:
        assert word not in blob, word
    kb_blob = json.dumps(CLINIC_KB).lower()
    for word in BANNED_WORDS:
        assert word not in kb_blob, word
    grounded = execute_tool("consult_clinic_kb", {"query": "tez bukhar aur body ache"})
    assert grounded["status"] == "ok"
    assert any(item.get("comfort_category") == "fever" for item in grounded["passages"])
    red = execute_tool("consult_clinic_kb", {"query": "chest mein tez dard aur saans lene mein dikkat"})
    assert any(item.get("id") == "sop-red-flags" for item in red["citations"])
    brief = execute_tool(
        "send_doctor_brief",
        {
            "patient_name": "Priya Nair",
            "time_slot": "09:30 AM",
            "symptoms": "tez bukhar aur body ache",
            "duration": "kal raat se",
            "urgency": "routine",
        },
    )
    assert brief["not_a_diagnosis"] is True
    refused = execute_tool(
        "book_appointment",
        {
            "patient_name": "Ravi",
            "time_slot": "10:00 AM",
            "symptoms": "chest mein tez dard, saans lene mein dikkat",
            "duration": "20 minutes",
        },
    )
    assert refused["status"] == "refused"
    with LOCK:
        ten = next(slot for slot in CLINIC_STATE["slots"] if slot["time"] == "10:00 AM")
        assert ten["booked"] is False
        assert CLINIC_STATE["emergency_alert"]["active"] is True
    escalated = execute_tool(
        "escalate_emergency",
        {"patient_name": "Ravi", "red_flag_symptom": "chest mein tez dard"},
    )
    assert escalated["hospitals"] == HOSPITALS
    assert escalated["do_not_book"] is True
    state = public_state()
    assert state["whatsapp_patient"]["patient_name"] == "Priya Nair"
    assert state["whatsapp_doctor"]["token"] == "A-02"
    assert any(item["tool"] == "book_appointment" for item in state["tool_logs"])
    assert any(item.get("citations") for item in state["tool_logs"] if item["tool"] == "consult_clinic_kb")
    assert any(item["service"] == "Enterprise SOP Grounding" for item in state["enterprise_trace"])
    assert is_red_flag("I feel like fainting")
    assert is_red_flag("heavy bleeding")
    assert not is_red_flag("Kal raat se tez bukhar aur body ache hai")
    reset_state()
    cleared = public_state()
    assert cleared["whatsapp_patient"] is None
    assert cleared["whatsapp_doctor"] is None
    assert cleared["emergency_alert"] is None
    assert cleared["tool_logs"] == []
    assert cleared["enterprise_trace"] == []
    assert cleared["slots"][0]["patient_name"] == "Meera Iyer"
    assert cleared["slots"][0]["booked"] is True
    assert cleared["slots"][1]["booked"] is False
    names = [item["name"] for item in FUNCTION_DECLARATIONS]
    assert names == [
        "consult_clinic_kb",
        "check_clinic_status",
        "nearest_slot",
        "book_appointment",
        "send_patient_whatsapp",
        "send_doctor_brief",
        "escalate_emergency",
    ]
    assert LIVE_CONFIG is not None
    print("self_check ok")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    hydrate_board()
    yield


app = FastAPI(title="Heard-First Voice Desk", lifespan=lifespan)


class ClockIn(BaseModel):
    mode: Literal["demo", "day", "live"]


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(ROOT / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/media/{name}")
async def media(name: str) -> FileResponse:
    if name not in {"caller.jpg", "clinic.jpg", "animation.gif"}:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(ROOT / "assets" / name)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "model": MODEL,
        "auth": "vertex",
        "project": VERTEX_PROJECT,
        "location": VERTEX_LOCATION,
        "voice": VOICE,
        "key_configured": True,
        "persistence": STORE.backend,
        "grounding": CLINIC_KB.get("grounding") or "enterprise-sop",
    }


@app.get("/api/state")
def state() -> dict[str, Any]:
    return public_state()


@app.post("/api/reset")
def reset() -> dict[str, Any]:
    reset_state()
    persist_board("reset")
    log.info("demo state reset")
    return public_state()


@app.post("/api/clock")
def set_clock(body: ClockIn) -> dict[str, Any]:
    with LOCK:
        CLINIC_STATE["clock_mode"] = body.mode
    return public_state()


def tool_activity_detail(name: str, result: dict[str, Any]) -> str:
    """Short line for the live-flow tape. Presentation only."""
    status = str(result.get("status") or "ok")
    if name == "consult_clinic_kb":
        citations = result.get("citations") or []
        ids = [str(item.get("id")) for item in citations if isinstance(item, dict) and item.get("id")]
        return ids[0] if ids else status
    if name == "nearest_slot":
        return str(result.get("earliest") or result.get("detail") or status)
    if name == "book_appointment":
        when = str(result.get("time_slot") or "")
        return f"{status} {when}".strip()
    if name == "escalate_emergency":
        return "Apollo & Narayana, HSR Layout" if status == "escalated" else status
    if name == "check_clinic_status":
        return str(result.get("detail") or status)[:72]
    return status


FIRESTORE_COLLECTIONS = {
    "book_appointment": "appointments/morning_book",
    "send_patient_whatsapp": "whatsapp_cards/latest",
    "send_doctor_brief": "doctor_briefs/morning_shift",
    "escalate_emergency": "alerts/current",
}


@app.websocket("/ws")
async def voice_socket(websocket: WebSocket) -> None:
    await websocket.accept()
    SOCKETS.add(websocket)
    browser_lock = asyncio.Lock()

    async def browser_send(payload: dict[str, Any]) -> None:
        async with browser_lock:
            await websocket.send_json(payload)

    async def activity(service: str, phase: str, **fields: object) -> None:
        # Presentation-only; a dropped status message must not stop a tool.
        payload: dict[str, object] = {"service": service, "phase": phase}
        for key, value in fields.items():
            if value:
                payload[key] = value
        with suppress(Exception):
            await browser_send({"activity": payload})

    async def execute_live_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        notifications: list[asyncio.Task[None]] = []

        def enqueue_sync(phase: str) -> None:
            notifications.append(asyncio.create_task(
                activity("firestore", phase, collection=FIRESTORE_COLLECTIONS.get(name, ""))
            ))

        def report_sync(phase: str) -> None:
            with suppress(RuntimeError):  # The loop may be closed during shutdown.
                loop.call_soon_threadsafe(enqueue_sync, phase)

        result = await asyncio.to_thread(execute_tool, name, args, on_sync=report_sync)
        if notifications:
            await asyncio.gather(*notifications)
        return result

    try:
        client = build_client()
        send_lock = asyncio.Lock()
        log.info(
            "opening live session model=%s project=%s location=%s voice=%s",
            MODEL,
            VERTEX_PROJECT,
            VERTEX_LOCATION,
            VOICE,
        )
        await activity("vertex", "connecting")
        async with client.aio.live.connect(model=MODEL, config=LIVE_CONFIG) as session:
            with LOCK:
                note_service("Vertex AI Live Audio", f"{MODEL} · {VERTEX_LOCATION}")
            await broadcast_state()
            await browser_send({"status": "live", "model": MODEL, "voice": VOICE})

            async def pump_client() -> None:
                heard_mic = False
                async for raw in websocket.iter_text():
                    try:
                        message = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(message, dict) or message.get("ping"):
                        continue
                    if message.get("audio"):
                        try:
                            pcm = base64.b64decode(message["audio"])
                        except Exception:
                            await browser_send({"error": "Audio chunk was not valid base64 PCM."})
                            continue
                        if len(pcm) < 2:
                            continue
                        if not heard_mic:
                            heard_mic = True
                            log.info("mic audio streaming")
                        async with send_lock:
                            await session.send_realtime_input(
                                audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                            )
                    elif as_text(message.get("text"), 600):
                        text = as_text(message.get("text"), 600)
                        log.info("caller text: %s", text[:120])
                        async with send_lock:
                            await session.send_realtime_input(text=text)

            async def handle_response(response: Any) -> None:
                content = getattr(response, "server_content", None)
                interrupted = bool(content and getattr(content, "interrupted", False))
                if interrupted:
                    log.info("barge-in")
                    await browser_send({"interrupted": True})
                if content and not interrupted:
                    sent_audio = False
                    turn = getattr(content, "model_turn", None)
                    parts = list(getattr(turn, "parts", None) or [])
                    for part in parts:
                        blob = getattr(part, "inline_data", None)
                        data = getattr(blob, "data", None) if blob is not None else None
                        if data:
                            await browser_send({"audio": to_b64(data)})
                            sent_audio = True
                        elif getattr(part, "text", None):
                            await browser_send({"transcript": {"role": "agent", "text": part.text}})
                    if not sent_audio and getattr(response, "data", None):
                        await browser_send({"audio": to_b64(response.data)})
                if content:
                    incoming = getattr(content, "input_transcription", None)
                    outgoing = getattr(content, "output_transcription", None)
                    if incoming and getattr(incoming, "text", None):
                        await browser_send({"transcript": {"role": "user", "text": incoming.text}})
                    if outgoing and getattr(outgoing, "text", None):
                        await browser_send({"transcript": {"role": "agent", "text": outgoing.text}})
                    if getattr(content, "turn_complete", False):
                        await browser_send({"turn_complete": True})
                tool_call = getattr(response, "tool_call", None)
                if not tool_call:
                    return
                function_responses = []
                for fc in tool_call.function_calls:
                    name = fc.name or ""
                    grounding = name == "consult_clinic_kb"
                    if grounding:
                        await activity("grounding", "running")
                    await activity("tool", "running", tool=name)
                    result = await execute_live_tool(name, plain_args(fc))
                    detail = tool_activity_detail(name, result)
                    tool_phase = "failed" if str(result.get("status")) == "error" else "done"
                    if grounding:
                        await activity(
                            "grounding",
                            "verified" if result.get("status") == "ok" else "failed",
                            detail=detail,
                        )
                    await activity("tool", tool_phase, tool=name, detail=detail, status=str(result.get("status") or ""))
                    await browser_send({"state_updated": True, "tool": {"name": name, "status": result.get("status", "ok")}})
                    await broadcast_state(skip=websocket)
                    function_responses.append(
                        types.FunctionResponse(
                            id=fc.id,
                            name=name,
                            response=json_safe(result),
                        )
                    )
                if function_responses:
                    async with send_lock:
                        await session.send_tool_response(function_responses=function_responses)

            async def pump_model() -> None:
                while True:
                    async for response in session.receive():
                        await handle_response(response)

            model_task = asyncio.create_task(pump_model())
            try:
                async with send_lock:
                    await session.send_realtime_input(text=greeting_cue(websocket.query_params.get("language")))
                await pump_client()
            finally:
                model_task.cancel()
                with suppress(asyncio.CancelledError):
                    await model_task
    except WebSocketDisconnect:
        log.info("caller hung up")
    except Exception as exc:
        log.exception("live session failed")
        with suppress(Exception):
            await browser_send({"error": safe_error(exc)})
    finally:
        SOCKETS.discard(websocket)
        with suppress(Exception):
            await websocket.close()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8080")),
        reload=False,
    )
