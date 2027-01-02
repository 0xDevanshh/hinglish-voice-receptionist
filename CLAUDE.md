# Hinglish Voice Receptionist

A browser-based AI receptionist for a group of hospitals. Patients speak in Hinglish to
check free slots and to book, reschedule or cancel appointments.

## Stack

- Backend: Python 3.12 with uv, FastAPI, Pipecat
- LLM: Sarvam `sarvam-105b-conversations`, with our own tool-calling loop (no LangChain)
- Speech: Sarvam AI, `saaras:v4` for STT and `bulbul:v4-flash` for TTS
- Database: Neon PostgreSQL (not Docker), SQLAlchemy 2 async, psycopg 3, Alembic
- Frontend: Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, ESLint, npm

FastAPI is the only backend. Do not create Next.js API routes or move backend
logic into Next.js.

## Database and booking

- Neon branches: main for development (`DATABASE_URL`), `test` for automated
  tests (`TEST_DATABASE_URL`).
- Only the test database may be cleared. Never reset, drop or downgrade anything
  in the development database.
- Never print, log or commit connection strings, patient names or phone numbers.
- Booking rules live in `backend/app/booking/service.py`. API routes and the
  voice agent must call these functions, not write their own queries.
- A partial unique index prevents double booking. Never automatically retry a
  failed booking.
- Every doctor belongs to a department, and every department to a hospital. Different hospitals
  have departments with the same name, so always compare IDs, never names.
- Use fake patient data only.

## Agent

- `backend/app/agent/` must not depend on HTTP, because the voice pipeline will
  reuse it. LLM providers go behind `backend/app/llm/base.py`.
- Confirmation is enforced in `agent/tools.py`, not only in the prompt. Only
  `confirm_pending_action` may change the database.
- Retry only LLM requests, never a tool that changes data. If a save's result is
  unknown, check the database first.
- Code writes the read-back, the PIN questions and the success sentences. The model writes the rest.
- An action for a date the patient did not ask for needs their agreement first. This
  is enforced in `agent/tools.py` too.
- `choose_doctor` stores the hospital, department and doctor in the conversation. The model never
  sends a doctor ID. `agent/names.py` matches names by sound. An unclear name, or one that the
  patient did not pick, is asked again and never guessed.
- Log only tool names, results and timings. Never log messages.
- Every program and script must call `install()` from `app/redaction.py`, or pipe its
  output through `python -m app.redaction`.
- Normal tests use `tests/fake_llm.py` and never call Sarvam.
- `python -m evals.run --run` costs money: tell me the estimate and wait for my
  OK first. Never weaken a check just to make it pass.

## Voice

- `backend/app/voice/` is an adapter around the agent. Booking and confirmation rules
  stay in `agent/`. Do not use Pipecat's own LLM service.
- History contains only what the patient heard. A read-back counts only after it has
  finished playing, and a save is never cancelled halfway.
- While patient words are held, a turn timer must be running. Otherwise the call gets
  stuck.
- Keep Pipecat's own logs off: they contain what patients say.
- In production, `voice/limits.py` counts calls per day in the database before a call
  starts. Never store a visitor's IP address, only its keyed hash.
- Never record or save audio. Normal tests use fake speech services. Live calls cost
  money: tell me the estimate and wait for my OK first.

## Patients and PINs

- Patients are known by mobile number and PIN (`backend/app/patients/pins.py`). Calls need
  no login, but nothing is booked, found or changed before `check_pin` succeeds. Then code
  limits every tool to that patient. Never trust a patient ID from the model or the browser.
- A PIN never reaches the AI model, history, transcript, logs or database as plain text.
  `agent/pin.py` replaces it with a placeholder first. Never speak it aloud.
- Never print or log `PIN_SECRET`. Changing it makes every saved PIN useless.
- Wrong tries are counted in the database, before the PIN is checked. Voice and web share
  the count. Use one message for a wrong number and a wrong PIN.
- Appointments without a patient are visible to staff only. Never link them by phone number.
- A PIN opens bookings at every hospital, so staff cannot reset it. Only the user runs
  `app.patients.reset_pin`.
- The booking pop-up comes from a server event after the save, never from the transcript.

## Staff dashboard

- Login and roles live in `backend/app/staff/`, and the backend checks them on every
  request. Only `/health`, `/public/hospitals`, voice calls and the login endpoints
  (`/auth`, `/patient/auth`) may work without a login.
- Patients log in at `/login`, which never mentions staff. Staff log in at `/staff`.
  Neither login opens the other's pages.
- Everyone sees only their own department. It comes from the login session, never from the
  request. Every new dashboard query must be limited to it, and another department's record must
  look as if it does not exist.
- `staff` manages appointments. `viewer` changes nothing, does not see staff emails, and gets
  patient names and phone numbers masked by the server (`staff/present.py`).
- The demo login (`create-demo`) is public, so it must stay a viewer. Only it may skip the
  password rules.
- Never ask for, print or log a password. The user runs the account commands.
- The browser calls `/api/*`, a Next.js rewrite. Requests that change data need the
  `X-Dashboard-Request` header and an allowed Origin.
- Every change to an appointment passes `by=` and is saved in `appointment_events` in the
  same transaction.
- Never cache dashboard data, and never put a phone number in a URL.

## Rules

- Do only the step I ask for.
- At the end of each step: run tests and lint, review the diff for secrets,
  commit, then push to main.
- Use Conventional Commits, e.g. "feat: add slot search".
- I am the only author. Never add Co-Authored-By, "Generated with", or session
  links to commits or PRs.
- Never force push, and never commit .env or API keys.
- If a check fails, fix it before pushing. If you cannot, stop and tell me.
- Check official docs before using a library API. Do not guess.
- Finish by explaining in simple English what you built, how I can test it, and
  one concept to learn for interviews.
