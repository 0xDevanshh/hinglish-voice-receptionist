# Hinglish Voice Receptionist

A browser-based AI receptionist for a clinic. Patients speak in Hinglish to
check free slots and to book, reschedule or cancel appointments.

## Stack

- Backend: Python 3.12 with uv, FastAPI, Pipecat (later)
- Speech: Sarvam AI for STT and TTS (later)
- Database: PostgreSQL via Docker (later)
- Frontend: Next.js (App Router), TypeScript, Tailwind CSS, ESLint, npm

FastAPI is the only backend. Do not create Next.js API routes or move backend
logic into Next.js.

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
