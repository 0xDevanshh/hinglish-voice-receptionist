# Hinglish Voice Receptionist

A browser-based AI receptionist for a clinic. Patients will speak in Hinglish to
check free slots and to book, reschedule or cancel appointments.

> **Work in progress.** So far there is only the project skeleton: a backend with
> a health check, and a page that shows whether the backend is online. Voice, AI
> and booking features are not built yet.

## Stack

- **Backend:** Python 3.12, uv, FastAPI
- **Frontend:** React, TypeScript, Vite
- **Planned:** Pipecat, Sarvam AI (speech-to-text and text-to-speech), PostgreSQL

## Setup on a Mac

You need [Homebrew](https://brew.sh).

```sh
brew install uv node
git clone https://github.com/0xDevanshh/hinglish-voice-receptionist.git
cd hinglish-voice-receptionist
cp .env.example .env
```

`SARVAM_API_KEY` can stay empty for now. Never commit `.env`.

### Run the backend

```sh
cd backend
uv sync
uv run uvicorn app.main:app --reload
```

Check it at <http://localhost:8000/health>.

### Run the frontend

In a second terminal, from the project root:

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The page should say "Backend is online".

## Checks

```sh
# In backend/
uv run pytest
uv run ruff check .
uv run ruff format --check .

# In frontend/
npm run lint
npm run build
```
