# Hinglish Voice Receptionist

A browser-based AI receptionist for a group of hospitals. Patients speak in Hinglish to
check free slots and to book, reschedule or cancel appointments.

> **Work in progress.** Patients talk to an AI receptionist that books, reschedules
> and cancels appointments, and see them online with their mobile number and a PIN.
> Staff manage their own department's appointments in a dashboard.

> **Use fake patient data only.** Mobile numbers are not verified, so anyone can
> register a number that is not theirs. A real clinic should verify them with an OTP.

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

Voice calls need two values in `.env`. Never commit that file.

- `SARVAM_API_KEY`: your key from Sarvam AI.
- `PIN_SECRET`: a random secret that protects the patients' PINs. From `backend/`, this
  adds one without showing it:

  ```sh
  uv run python -c "import secrets; print('\nPIN_SECRET=' + secrets.token_urlsafe(48))" >> ../.env
  ```

  Do this once, and delete any empty `PIN_SECRET=` line above it. With another secret,
  no saved PIN works. Restart the backend after changing `.env`.

### Set up the database

1. Create a [Neon](https://neon.com) project with a second branch called `test`.
2. In `.env`, set `DATABASE_URL` to the main branch's connection string and
   `TEST_DATABASE_URL` to the `test` branch's.
3. Create the tables, and add 3 fictional hospitals with 4 departments each and 2 doctors
   in every department:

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

Open <http://localhost:3000> and click **Talk to receptionist**. Please use fake names
and phone numbers.

Next.js passes API requests to `http://localhost:8000` by default. To change that, copy
`frontend/.env.example` to `frontend/.env.local` and edit it.

## Patients and PINs

Anyone can call without logging in. The receptionist asks for a mobile number and a
4-digit PIN before it saves or shows anything.

- **New number:** the patient chooses a PIN. The patient and the first booking are saved
  together, or not at all.
- **Known number:** the PIN must match before the patient can book, find, move or cancel.
  Code limits every tool to that patient, whatever the AI model asks for.
- **Online:** at <http://localhost:3000/login>, the number and PIN show that patient's
  appointments.
- **Private:** the PIN can be spoken or typed on the screen. Code handles it, and replaces
  it with a placeholder before text reaches the AI model, transcript or logs. A spoken PIN
  still goes to Sarvam as audio. A typed one does not.
- **Storage:** only an Argon2 hash is saved, mixed with `PIN_SECRET`. There are only 10,000
  PINs, so without a secret kept outside the database, leaked hashes would be easy to guess.
- **Lock:** 5 wrong PINs lock a number for 15 minutes, counting calls and the website
  together. Each IP address also has a limit.
- **One PIN for all hospitals:** a patient sees their bookings from every hospital.
- **Forgotten PIN:** only the owner can reset it, with a command, because it opens bookings
  at every hospital. From `backend/`, run `uv run python -m app.patients.reset_pin`. The new
  PIN is shown once, and the patient is logged out everywhere.

Known limits: anyone can lock a number by trying wrong PINs, slow guessing over many days
is still possible, and a caller can find out whether a number is registered.

Bookings made by staff, and those from before PINs, are visible only to that department's
staff.

## Staff dashboard

Staff log in at <http://localhost:3000/staff> with their hospital, department, email and
password. All four must match. There is no public sign-up. Create users yourself, from
`backend/`. Each command asks for what it needs:

```sh
uv run python -m app.staff.users create
uv run python -m app.staff.users assign           # move a user to a department
uv run python -m app.staff.users reset-password   # also logs the user out everywhere
uv run python -m app.staff.users create-demo      # the public demo login
```

Users from before departments existed cannot log in until `assign` gives them one.

| Role | Can do in their own department |
| --- | --- |
| `staff` | See, book, reschedule and cancel appointments, and search by phone number |
| `viewer` | See everything except full patient names and phone numbers, and change nothing |

- **One department only.** The backend takes the department from the login, never from the
  request. Anything in another department gets the same answer as something that does not
  exist.
- **Masking** happens on the server, so a viewer's browser never receives the full details.
- **The demo login is public.** Its email and password are in
  `backend/app/staff/accounts.py`, and it is always a viewer. Never create it in a
  database with real patients.
- **Login:** passwords are hashed with Argon2. The session is stored in the database
  and its cookie cannot be read by JavaScript. It ends after 1 hour without use or 8
  hours in total. Five attempts in 15 minutes block that email for a while.
- **One address:** the browser calls `/api/*` on the website, and Next.js passes the
  request on to FastAPI, which checks the login and role every time.
- **Activity** shows who booked, moved or cancelled an appointment: the
  voice agent, staff, or the chat agent for bookings from the old text chat. Viewers do
  not see which staff member it was.
- **Automatic refresh** runs every 15 seconds and stops while the tab is hidden.
- **Production:** set `ENVIRONMENT=production`, so the login cookie needs HTTPS, and
  add the website's address to `CORS_ORIGINS`. The limit for each IP address needs the
  visitor's real address, so set Uvicorn's `FORWARDED_ALLOW_IPS` to your proxy's address
  only. Calls are open to everyone and cost money, so check the daily limits below first.

## API

These endpoints need a staff or viewer login, and cover only that user's department:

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

These are for patients:

| Action | Endpoint | Login |
| --- | --- | --- |
| Hospitals, departments and doctors | `GET /public/hospitals` | none |
| Start a voice call | `POST /voice/calls` | none, the call asks for the PIN |
| Log in | `POST /patient/auth/login` | number and PIN |
| Own appointments | `GET /patient/appointments` | patient |

- Slots are 30 minutes, and times are returned in Asia/Kolkata.
- Phone numbers go in the request body, never in the URL.
- A `503` means the result is unknown. Check the appointments before trying again.

## The agent

- **One question at a time:** hospital, department, doctor, then date and time. Anything the
  patient already said is not asked again.
- **Names are never guessed.** They come from the database and are matched by sound, so
  "सिटी" finds City Hospital. If a name is unclear, or the patient has not picked one, code
  refuses it and the agent asks. Changing the hospital clears the choices after it.
- **Nothing is saved without a yes.** A "prepare" tool only stores a pending
  action, and the details are read back. The "confirm" tool fails unless the
  patient has answered since then. Code enforces this, not the prompt.
- **Logs** contain tool names, results and timings, but no messages, names or
  phone numbers. Connection details and keys are hidden by `app/redaction.py`.
- **Privacy:** what patients say is sent to Sarvam AI, which keeps workspace data until
  you set a retention period in its dashboard.
- **Emergencies:** clear emergency words always get the advice to call 112, even
  if the model is down. This is a demo and not a medical service.

## Voice receptionist

```mermaid
flowchart LR
    Browser["Browser: microphone and speaker"] -- "audio (WebRTC)" --> STT["Sarvam speech to text"]
    STT -- text --> Turns["Turn handling: pauses, interruptions, phone numbers"]
    Turns --> Agent["Agent and its tools"]
    Keypad["On-screen PIN keypad"] --> Turns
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
  other date until the patient has heard about it and agreed.
- **A save is never cut off** by an interruption or the end of a call.
- **Limits:** 5 minutes a call, 2 calls at once, and a call ends after 30 seconds
  of silence. Change the number of calls with `VOICE_MAX_CALLS`.
- **Daily limits:** in production, one visitor can start 2 calls a day, and all visitors
  together 20. Change them with `VOICE_DAILY_CALLS_PER_VISITOR` and `VOICE_DAILY_CALLS`.
  A visitor means one IP address, which a family, an office or a mobile network can share.
- **Privacy:** audio is sent to Sarvam AI. This app does not record or save it.
- **Local use only.** Calls connect directly to the backend, so calls over the
  internet would also need a TURN server.

### Measured delay

From the moment the patient stops speaking until the browser plays the reply,
measured in Chrome on one 150-second test call with generated speech (11 turns,
January 2027, before PINs and hospitals were added):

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

Twelve scripted text conversations with the real model. They use fake patients and the
test database, and they cost money. All 12 passed in the last run, which was before PINs
and hospitals were added. The updated conversations have not been run with the real model yet.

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
