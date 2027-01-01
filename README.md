# Hinglish Voice Receptionist

A browser-based AI receptionist for a clinic. Patients speak in Hinglish to
check free slots and to book, reschedule or cancel appointments.

> **Work in progress.** Patients can talk or type to an AI receptionist that
> books, reschedules and cancels appointments. Staff manage them in a dashboard.

> **Use fake patient data only.** Patients have no login, so anyone who knows a
> phone number can find, move or cancel its bookings through chat or voice.

## Stack

- **Backend:** Python 3.12, uv, FastAPI, SQLAlchemy 2, Alembic
- **Database:** Neon PostgreSQL
- **AI:** Sarvam `sarvam-105b-conversations`, with a hand-written tool-calling loop
- **Voice:** Pipecat with WebRTC, Sarvam `saaras:v4` (speech to text) and
  `bulbul:v4-flash` (text to speech)
- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui

## Setup on a Mac

You need [Homebrew](https://brew.sh).

```sh
brew install uv node
git clone https://github.com/0xDevanshh/hinglish-voice-receptionist.git
cd hinglish-voice-receptionist
cp .env.example .env
```

Set `SARVAM_API_KEY` in `.env` to use the chat and voice calls. Never commit `.env`.

### Set up the database

1. Create a [Neon](https://neon.com) project with a second branch called `test`.
2. In `.env`, set `DATABASE_URL` to the main branch's connection string and
   `TEST_DATABASE_URL` to the `test` branch's.
3. Create the tables and add three fictional doctors:

```sh
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.seed
```

The seed command is safe to run again.

### Run the backend

```sh
cd backend
uv sync
uv run uvicorn app.main:app --reload
```

Check it at <http://localhost:8000/health>. The API is
described at <http://localhost:8000/docs>.

### Run the frontend

In a second terminal, from the project root:

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. The page should say "Backend: online", and you can
chat with the receptionist or click **Talk to receptionist**. Please use fake names and phone numbers.

Next.js passes API requests to `http://localhost:8000` by default. To change that, copy
`frontend/.env.example` to `frontend/.env.local` and edit it.

## Staff dashboard

Staff log in at <http://localhost:3000/login> to see and manage appointments. There
is no public sign-up. Create users yourself, from `backend/`:

```sh
uv run python -m app.staff.users create --role staff
uv run python -m app.staff.users create --role viewer
uv run python -m app.staff.users reset-password   # also logs the user out everywhere
uv run python -m app.staff.users create-demo      # the public demo login
```

| Role | Can do |
| --- | --- |
| `staff` | See, book, reschedule and cancel appointments, and search by phone number |
| `viewer` | See everything, including patient names and phone numbers, but change nothing |

- **The demo login is public.** Its email and password are in
  `backend/app/staff/accounts.py`, and it is always a viewer. Never create it in a
  database with real patients.
- **Login:** passwords are hashed with Argon2. The session is stored in the database
  and its cookie cannot be read by JavaScript. It ends after 1 hour without use or 8
  hours in total. Five attempts in 15 minutes block that email for a while.
- **One address:** the browser calls `/api/*` on the website, and Next.js passes the
  request on to FastAPI, which checks the login and role every time.
- **Activity** shows who booked, moved or cancelled an appointment: the voice agent,
  the chat agent or staff. Viewers do not see which staff member it was.
- **Automatic refresh** runs every 15 seconds and stops while the tab is hidden.
- **Production:** set `ENVIRONMENT=production`, so the login cookie needs HTTPS, and
  add the website's address to `CORS_ORIGINS`.

## API

Every endpoint below needs a login. Patients use only `/chat` and voice calls.

| Action | Endpoint | Role |
| --- | --- | --- |
| Overview numbers | `GET /dashboard/summary` | any |
| Doctors with schedules | `GET /dashboard/doctors` | any |
| History of changes | `GET /dashboard/activity` | any |
| List doctors | `GET /doctors` | any |
| Free slots | `GET /doctors/{doctor_id}/slots?date=YYYY-MM-DD` | any |
| List appointments | `GET /appointments` | any |
| Book | `POST /appointments` | staff |
| Search by phone | `POST /appointments/search` | staff |
| Reschedule | `POST /appointments/{appointment_id}/reschedule` | staff |
| Cancel | `POST /appointments/{appointment_id}/cancel` | staff |

- Slots are 30 minutes, and times are returned in Asia/Kolkata.
- Phone numbers go in the request body, never in the URL.
- A `503` means the result is unknown. Check the appointments before trying again.

## Chat receptionist

`POST /chat` takes a `message` and, after the first reply, the `session_id`.

- **Nothing is saved without a yes.** A "prepare" tool only stores a pending
  action, and the details are read back. The "confirm" tool fails unless the
  patient has sent a new message since then. Code enforces this, not the prompt.
- **Chats are kept in memory.** They are lost when the backend restarts, and they
  end after 30 minutes without a message. Run only one backend process.
- **Limits:** 500 characters a message, 50 messages a chat, 500 chats at once,
  and one message at a time in each chat.
- **Logs** contain tool names, results and timings, but no messages, names or
  phone numbers. Connection details and keys are hidden by `app/redaction.py`.
- **Privacy:** messages are sent to Sarvam AI, which keeps workspace data until
  you set a retention period in its dashboard.
- **Emergencies:** clear emergency words always get the advice to call 112, even
  if the model is down. This is a demo and not a medical service.

## Voice receptionist

```mermaid
flowchart LR
    Browser["Browser: microphone and speaker"] -- "audio (WebRTC)" --> STT["Sarvam speech to text"]
    STT -- text --> Turns["Turn handling: pauses, interruptions, phone numbers"]
    Turns --> Agent["Agent and its tools (shared with chat)"]
    Agent --> Booking["Booking service"] --> DB[("Neon PostgreSQL")]
    Agent <--> LLM["Sarvam LLM"]
    Agent -- "reply" --> TTS["Sarvam text to speech"]
    TTS -- "audio (WebRTC)" --> Browser
```

Everything between the browser, Sarvam and Neon runs inside the FastAPI backend.

- **A "haan" counts only after the whole read-back has played.** If the patient
  interrupts it, nothing is saved and the details are read again.
- **Phone numbers can be spoken in parts.** An incomplete number gets a longer
  pause, and then the receptionist says which digits it heard.
- **Another date needs a yes.** If the day is closed or full, code stops any
  other date until the patient has heard about it and agreed. Chat does this too.
- **A save is never cut off** by an interruption or the end of a call.
- **Limits:** 5 minutes a call, 2 calls at once, and a call ends after 30 seconds
  of silence. Change the number of calls with `VOICE_MAX_CALLS`.
- **Privacy:** audio is sent to Sarvam AI. This app does not record or save it.
- **Local use only.** Calls connect directly to the backend, so calls over the
  internet would also need a TURN server.

### Measured delay

From the moment the patient stops speaking until the browser plays the reply,
measured in Chrome on one 150-second test call with generated speech (11 turns,
January 2027):

| | Time |
| --- | --- |
| **Median** (target: under 1.5 s) | **1.42 s** |
| Slowest | 2.29 s |

Typical parts of one reply: about 0.1 s for the final text, 0.2 s for the agent
(0.5 s or more when it uses the database), and 0.2 s for the first sound. Most of
the rest is the 0.4 s of silence that shows the patient has finished, plus
detecting it, the network and audio buffering. An earlier test measured a median
of 1.63 s, so expect it to vary.

### Live evaluation

Twelve scripted conversations with the real model. They use fake patients and the
test database, and they cost money.

```sh
cd backend
uv run python -m evals.run          # shows the estimate only
uv run python -m evals.run --run    # runs them, and stops at Rs 15
```

## Checks

```sh
# In backend/
uv run pytest                 # all tests; needs TEST_DATABASE_URL
uv run pytest -m "not db"     # works without internet
uv run ruff check .
uv run ruff format --check .

# In frontend/
npm run lint
npm run build
```
