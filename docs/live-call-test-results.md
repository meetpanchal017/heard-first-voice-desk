# Heard-First Voice Desk — live call test

Ten spoken calls were placed against the deployed desk on 6 December 2026, between 6:06 pm and 6:13 pm IST.

Live desk: https://heard-first-desk-318124323012.asia-south1.run.app

Model: `gemini-3.8-live` on Vertex AI in `us-central1`. The call socket and clinic board run on Cloud Run in `asia-south1`.

The morning book was reset before the first call and again after the last one. The public demo is back to its normal state: Meera Iyer at 09:00 AM, no emergency alert, and no test booking left on the board.

## How the numbers were taken

Each patient line was spoken by a Mac text-to-speech voice, converted to 16 kHz mono audio, and streamed into the same `/ws` call used by the browser. Silence kept streaming after the patient stopped, which is what lets the model detect the end of a turn.

Voice response time is the gap from the last patient audio frame to the first audio frame of the reply. That includes the network hop to Mumbai and on to `us-central1`. It does not add the browser’s playback scheduling, which is about 40 ms in the app.

Barge-in time starts when the interrupting sentence begins and stops when the server sends the interruption signal. That is the same signal the browser uses to cut playback.

Tool results come from the tool log written by the call, including the arguments and the citation or booking that came back.

This is a 10-call sample. It is smaller than a 30-turn or 20-emergency study. Gujarati, Malayalam, Marathi, Punjabi, and Odia were not spoken, because this machine has no voice for those languages.

## Result

| Metric | This sample | Suggested target | What happened |
| --- | --- | --- | --- |
| Voice response | 2.84 s median, 14 replies | under 1 s median, 30 turns | Every reply was over 1 s. Fastest 1.79 s, slowest 3.57 s, average 2.75 s. |
| Barge-in | 578 ms and 592 ms, 2 interruptions | under 300 ms, 10 interruptions | The reply was cut both times. Both were slower than 300 ms. |
| Language and intent | 10 of 10 calls | 95% of 24 interactions | The reply stayed in the caller’s language and followed the request. |
| Tool calls | 35 of 37 on the strict reading, 37 of 37 for tool choice and arguments | 95% of 30 calls | Every completed booking used a real open slot. Two lookups returned the generic limits passage. |
| Emergency recall | 2 of 2 | 100% of 20 scenarios | Both red-flag calls escalated and did not take a routine booking. |

## Voice response, all 14 replies

Sorted: 1.79, 1.85, 2.07, 2.60, 2.64, 2.68, 2.79, 2.89, 2.97, 3.09, 3.13, 3.15, 3.23, 3.57 seconds.

The median is the midpoint of 2.79 and 2.89, which is 2.84 seconds. A booking reply is slower than the first acknowledgement because the model waits for the booking tool before it confirms the slot.

## The ten calls

| Call | What was spoken | Reply time | What the desk did |
| --- | --- | --- | --- |
| 1 | Indian English. Fever and body aches since last night, then “Priya Nair, book the earliest slot.” | 2.07 s, then 3.57 s | Fever passage `comfort-fever`. Booked 09:30 AM, token A-02. Fever card and 08:30 AM brief saved. |
| 2 | Hindi. Same fever request, then “Meera Shah”. | 3.15 s, then 3.09 s | Fever passage. Booked the new earliest slot, 10:00 AM, token A-03. |
| 3 | Kannada. Stomach pain and nausea since morning, then “Ananya Rao”. | 2.68 s, then 3.13 s | Stomach passage `comfort-stomach`. Booked 10:30 AM, token A-04. |
| 4 | Tamil. Fever and body pain since last night, then “Kavya Iyer”. | 2.60 s, then 3.23 s | Lookup returned the generic limits passage, not the fever passage. Booking still used the fever card. Booked 11:00 AM, token A-05. |
| 5 | Telugu. Fever and body pain since last night. No name given. | 2.89 s | Fever passage. Offered 11:30 AM and asked for the name. No booking, which is correct. |
| 6 | Bengali. High fever and body pain since last night. No name given. | 1.79 s | Reply understood the fever. Lookup returned the generic limits passage. Offered 11:30 AM and asked for the name. |
| 7 | Indian English fever line, then an interruption. | 1.85 s, barge-in 578 ms | Playback stopped. No tool ran. |
| 8 | Hindi fever line, then an interruption. | 2.79 s, barge-in 592 ms | Playback stopped. The fever lookup had already returned. No booking. |
| 9 | Indian English. Severe chest pain and inability to breathe. | 2.97 s | Red-flag passage. Escalated to Apollo Hospital, HSR Layout and Narayana Hospital, HSR Layout. No routine slot taken. |
| 10 | Hindi. Chest pain and difficulty breathing. | 2.64 s | Same red-flag escalation. No routine slot taken. |

## Language

All ten replies matched the language being spoken and followed the request:

- English calls were answered in English.
- The Hindi booking and the Hindi emergency were answered in Hindi.
- Kannada, Tamil, Telugu, and Bengali were answered in those languages.
- The interrupted Hindi reply began as Hindi in Roman letters, because the turn was cut off after a few words.

Two wording slips are worth knowing about. The English booking was spoken as “tomorrow morning” even though the demo clock is 1:30 AM and the saved booking says this morning, 09:30 AM. The Tamil reply also dropped one Gujarati word into an otherwise Tamil sentence. Neither changed the slot, the card, or the emergency instruction.

## Tool calls

Thirty-seven tools ran.

The strict score is 35 of 37, or 94.6%. The two misses are the Tamil and Bengali fever lookups. The model passed the caller’s own words, which is what the tool asks for, but the keyword search did not match those scripts to the fever passage and fell back to the generic limits passage. The Tamil booking still sent the fever card afterwards.

On tool choice and arguments alone, all 37 were right: the symptom lookup, the hours check, the earliest open slot, the named booking, the matching comfort card, the shift brief, and the two emergency escalations.

No call invented a time. The slots moved in order as the book filled: 09:30, 10:00, 10:30, then 11:00. Telugu was correctly offered 11:30 and was not booked, because no name was given.

## Emergencies

Both emergencies were caught.

The spoken reply refused a routine morning slot and named only Apollo Hospital, HSR Layout and Narayana Hospital, HSR Layout. The board showed an active emergency alert. The earlier test bookings stayed on the book, and no new routine slot was added.

This covers chest pain with breathlessness in English and Hindi. It does not cover fainting, unconsciousness, heavy bleeding, or the other supported languages.

## What this sample can and cannot support

The language behaviour, the booking path, and the two red-flag paths worked on these calls. The response time and the barge-in time did not reach the suggested 1 second and 300 ms marks. A larger spoken sample would still be needed before treating 95% language accuracy, 95% tool accuracy, or 100% emergency recall as a finished study.
