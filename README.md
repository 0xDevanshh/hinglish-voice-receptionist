# Hinglish Voice Receptionist

A browser-based AI receptionist for a clinic. Patients will speak in Hinglish to
check free slots and to book, reschedule or cancel appointments.

> **Work in progress.** So far patients can type to an AI receptionist that books,
> reschedules and cancels appointments. Voice is not built yet.

> **Do not deploy this publicly.** The API has no login yet, so anyone who can
> reach it can use it. Use fake patient data only.

## Stack

- **Backend:** Python 3.12, uv, FastAPI, SQLAlchemy 2, Alembic
- **Database:** Neon PostgreSQL
- **AI:** Sarvam `sarvam-105b-conversations`, with a hand-written tool-calling loop
- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS
- **Planned:** Pipecat, Sarvam AI (speech-to-text and text-to-speech)

## Setup on a Mac

You need [Homebrew](https://brew.sh).

```sh
brew install uv node
git clone https://github.com/0xDevanshh/hinglish-voice-receptionist.git
cd hinglish-voice-receptionist
cp .env.example .env
```

Set `SARVAM_API_KEY` in `.env` to use the chat. Never commit `.env`.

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

Check it at <http://localhost:8000/health>. Try the API at
<http://localhost:8000/docs>.

### Run the frontend

In a second terminal, from the project root:

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. The page should say "Backend: online", and you can
chat with the receptionist. Please use fake names and phone numbers.

The frontend calls `http://localhost:8000` by default. To change that, copy
`frontend/.env.example` to `frontend/.env.local` and edit it.

## Booking API

| Action | Endpoint |
| --- | --- |
| List doctors | `GET /doctors` |
| Free slots | `GET /doctors/{doctor_id}/slots?date=YYYY-MM-DD` |
| Book | `POST /appointments` |
| Find upcoming appointments by phone | `POST /appointments/lookup` |
| Reschedule | `POST /appointments/{appointment_id}/reschedule` |
| Cancel | `POST /appointments/{appointment_id}/cancel` |

- Slots are 30 minutes, and times are returned in Asia/Kolkata.
- Phone numbers go in the request body, never in the URL. Rescheduling and
  cancelling need the phone number used for the booking.
- A `503` means the result is unknown. Look up the patient's appointments before
  trying again.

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
  phone numbers.
- **Privacy:** messages are sent to Sarvam AI, which keeps workspace data until
  you set a retention period in its dashboard.
- **Emergencies:** clear emergency words always get the advice to call 112, even
  if the model is down. This is a demo and not a medical service.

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
