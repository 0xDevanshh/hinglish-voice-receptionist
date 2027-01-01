# Hinglish Voice Receptionist

A browser-based AI receptionist for a clinic. Patients will speak in Hinglish to
check free slots and to book, reschedule or cancel appointments.

> **Work in progress.** So far there is a booking API with a database, and a page
> that shows whether the backend is online. Voice and AI are not built yet.

> **Do not deploy this publicly.** The API has no login yet, so anyone who can
> reach it can use it. Use fake patient data only.

## Stack

- **Backend:** Python 3.12, uv, FastAPI, SQLAlchemy 2, Alembic
- **Database:** Neon PostgreSQL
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

`SARVAM_API_KEY` can stay empty for now. Never commit `.env`.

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

Open <http://localhost:3000>. The page should say "Backend: online".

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
