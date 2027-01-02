# Hinglish Voice Receptionist

A real-time AI voice receptionist for a group of hospitals. Patients open a web page, speak
in Hinglish, Hindi or English, and book, reschedule or cancel an appointment. Staff manage
the same appointments in a dashboard.

> **Demo project.** The hospitals and doctors are fictional. Please use fake names and
> phone numbers. It is not a medical service.

## Results

| | |
| --- | --- |
| Reply delay, from the end of speech to the first sound | **1.42 s median**, 2.29 s slowest ([how it was measured](#measured-delay)) |
| Scripted conversations with the real model | **12 of 12 passed**, up from 8 of 12 in the first run ([details](#live-evaluation)) |
| Backend tests | **568**, with no paid API calls |

## Features

**For patients**

- Talk in the browser, interrupt at any time, and follow a live transcript.
- Choose a hospital, department, doctor and time in conversation. Details already given are
  not asked again.
- Say a phone number in parts, with pauses or words like "double nine".
- See all appointments online with a mobile number and a 4-digit PIN.

**For staff**

- Dashboard with today's numbers, charts, appointments, doctors and a history of changes.
- Book for walk-in patients, reschedule, cancel, and search by phone number.
- Each user sees only their own department. Viewers are read-only and get masked patient
  details.

## How it works

```mermaid
flowchart LR
    Patient["Patient's browser"] -- "voice (WebRTC)" --> STT["Sarvam speech to text"]
    STT --> Turns["Turn handling"]
    Turns --> Agent["Agent and its tools"]
    Agent <--> LLM["Sarvam LLM"]
    Agent --> TTS["Sarvam text to speech"]
    TTS -- "voice (WebRTC)" --> Patient
    Agent --> Booking["Booking service"]
    Staff["Staff dashboard"] -- "HTTP" --> Booking
    Booking --> DB[("PostgreSQL")]
```

Voice calls and the dashboard use the same booking service, so the same rules apply to both.

### Design decisions

- **The model cannot save anything by itself.** One tool prepares an action and the details
  are read back. A second tool saves it, and fails unless the patient has answered since the
  read-back finished playing. Code enforces this, not the prompt.
- **The database prevents double booking.** A partial unique index allows one booked
  appointment per doctor and time, even when two requests arrive together. A cancelled slot
  can be booked again.
- **Names are never guessed.** Hospital, department and doctor names come from the database
  and are matched by sound, so "सिटी" finds City Hospital. An unclear name is asked again.
- **Pauses depend on context.** A reply normally starts after 0.4 s of silence, but an
  incomplete phone number gets a longer wait.
- **The PIN never reaches the language model.** Code replaces it with a placeholder before
  text reaches the model, transcript or logs.
- **The tool-calling loop is hand-written,** without LangChain. Tests use a fake model and
  fake speech services.

## Tech stack

| Part | Tools |
| --- | --- |
| Voice | Pipecat, WebRTC, Sarvam `saaras:v4` (speech to text), `bulbul:v4-flash` (text to speech) |
| AI agent | Sarvam `sarvam-105b-conversations`, own tool-calling loop |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, uv |
| Database | PostgreSQL on Neon |
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui |
| Quality | pytest, ruff, ESLint |

```text
backend/
  app/agent/      conversation, tools, names, dates and safety rules
  app/voice/      WebRTC calls, turn handling and speech services
  app/booking/    booking rules, used by both voice and dashboard
  app/patients/   PINs and patient login
  app/staff/      staff login, roles and dashboard reports
  evals/          scripted conversations with the real model
  migrations/     database migrations
  tests/
frontend/
  app/            pages: home, patient, staff login and dashboard
  components/     interface components
```

## Quick start

You need [uv](https://docs.astral.sh/uv/), Node.js 22, a free [Neon](https://neon.com)
database and a [Sarvam AI](https://www.sarvam.ai) API key. Voice calls use paid Sarvam credits.

**1. Get the code**

```sh
git clone https://github.com/0xDevanshh/hinglish-voice-receptionist.git
cd hinglish-voice-receptionist
cp .env.example .env
```

**2. Fill in `.env`.** Never commit this file.

| Setting | Value |
| --- | --- |
| `SARVAM_API_KEY` | Your Sarvam key |
| `DATABASE_URL` | Connection string of your main Neon branch |
| `TEST_DATABASE_URL` | Connection string of a second branch, called `test`. Tests clear it. |
| `PIN_SECRET` | A random secret of at least 32 characters. With another one, no saved PIN works. |

This prints a secret that you can paste in:

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

**3. Create the tables and demo data, and start the backend**

```sh
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.seed
uv run uvicorn app.main:app --reload
```

**4. Start the website** in a second terminal, from the project folder

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000> and click **Talk to receptionist**. Restart the backend after
changing `.env`.

**5. Create a dashboard user** from `backend/`, then log in at <http://localhost:3000/staff>

```sh
uv run python -m app.staff.users create           # asks for everything it needs
uv run python -m app.staff.users assign           # move a user to a department
uv run python -m app.staff.users reset-password   # also logs the user out everywhere
uv run python -m app.staff.users create-demo      # public, read-only demo login
```

## Tests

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

### Live evaluation

Twelve scripted text conversations with the real model check the saved data and tool calls,
not the exact wording. They cover bookings in three languages, a taken slot, a closed day, a
medical question, an emergency and an attempt to break the rules.

The 12 of 12 result is from before PINs and hospitals were added. The conversations have been
updated since, but not yet run again with the real model. Running them costs money:

```sh
uv run python -m evals.run          # shows the estimate only
uv run python -m evals.run --run    # runs them, and stops at Rs 15
```

### Measured delay

Measured in Chrome on one 150-second local test call with generated speech: 11 turns, from
the moment the patient stops speaking until the browser plays the reply. This was also before
PINs and hospitals were added. An earlier call had a median of 1.63 s, so expect it to vary.

| Part of a typical reply | Time |
| --- | --- |
| Waiting for silence, plus the network and audio buffering | about 0.9 s |
| Final text from speech to text | about 0.1 s |
| Agent | about 0.2 s, or 0.5 s and more with the database |
| First sound from text to speech | about 0.2 s |

## Security and privacy

- **PINs and passwords** are stored as Argon2 hashes. PINs are also mixed with `PIN_SECRET`,
  because there are only 10,000 of them.
- **Wrong tries:** 5 wrong PINs lock a number for 15 minutes, counting calls and the website
  together. Staff logins are limited too.
- **Sessions** are kept in the database, with a cookie that JavaScript cannot read. Requests
  that change data are protected against CSRF.
- **Access** is checked by the backend on every request. Another department's record gets the
  same answer as one that does not exist.
- **Logs** contain tool names, results and timings, but no messages, names or phone numbers.
- **Audio** goes to Sarvam AI for processing. This app does not record it. Sarvam keeps
  workspace data until you set a retention period in its dashboard.
- **Emergencies:** clear emergency words always get the advice to call 112.

### Known limits

- Mobile numbers are not verified. A real clinic should verify them with an OTP.
- Anyone can lock a number by trying wrong PINs, slow guessing over many days is possible,
  and a caller can find out whether a number is registered.
- A forgotten PIN can only be reset by the owner, with
  `uv run python -m app.patients.reset_pin`, because it opens bookings at every hospital.
- Calls have only been tested on a local computer. Over the internet, some networks would
  need a TURN server.

## Running it in production

- Set `ENVIRONMENT=production`, so that login cookies need HTTPS and daily call limits apply.
- Add the website's address to `CORS_ORIGINS`.
- Set Uvicorn's `FORWARDED_ALLOW_IPS` to your proxy's address only. The limits for each
  visitor need the real IP address.
- Run one backend process. Active calls are kept in its memory.
- The demo login's password is public, in `backend/app/staff/accounts.py`. Never create that
  login in a database with real patients.

| Call limit | Default | Setting |
| --- | --- | --- |
| Calls at once | 2 | `VOICE_MAX_CALLS` |
| Calls a day for one visitor (IP address) | 2 | `VOICE_DAILY_CALLS_PER_VISITOR` |
| Calls a day in total | 20 | `VOICE_DAILY_CALLS` |
| Length of one call | 5 minutes | fixed |

[`.env.example`](.env.example) lists all backend settings. The website finds the backend
through `BACKEND_URL`, described in [`frontend/.env.example`](frontend/.env.example).

## API

With the backend running, the full API is described at <http://localhost:8000/docs>.

| Action | Endpoint | Login |
| --- | --- | --- |
| Hospitals, departments and doctors | `GET /public/hospitals` | none |
| Start a voice call | `POST /voice/calls` | none, the call asks for the PIN |
| Patient login | `POST /patient/auth/login` | number and PIN |
| Own appointments | `GET /patient/appointments` | patient |
| Overview, doctors and history | `GET /dashboard/summary`, `/dashboard/doctors`, `/dashboard/activity` | staff or viewer |
| Doctors and free slots | `GET /doctors`, `GET /doctors/{doctor_id}/slots` | staff or viewer |
| List appointments | `GET /appointments` | staff or viewer |
| Book | `POST /appointments` | staff |
| Search by phone | `POST /appointments/search` | staff |
| Reschedule or cancel | `POST /appointments/{appointment_id}/reschedule`, `/cancel` | staff |

Slots are 30 minutes, and times are in Asia/Kolkata. Phone numbers are never in a URL. A `503`
from a booking means the result is unknown, so check the appointments before trying again.
