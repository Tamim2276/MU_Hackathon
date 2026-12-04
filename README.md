# CHA-BAGAN OPS AI

AI incident commander for a service mesh — AI Builders Hackathon 2026 Grand Finale.
Team: Ariful · Yeaser · Ragib. The team plan and contract is [`BUILD_PLAN.md`](BUILD_PLAN.md).

## Quick start

```bash
cp .env.example .env          # fill GEMINI_API_KEY locally; never commit .env
make setup                    # Python 3.12 venv from backend/requirements.lock + frontend npm ci
make db-up                    # PostgreSQL 16 in Docker
make test                     # fast suite: unit + contract + architecture
make api                      # API on :8000   (http://localhost:8000/healthz)
make worker                   # background loops
make fe                       # Next.js on :3000
```

Organiser material (fixtures, tools, acceptance cases, telemetry stack, starter kit, statement) is copied
unchanged from https://github.com/LotifurShabbir/pset_final.

Full README (configuration, demo roles, reset/seed, AI approach, readings and assumptions, limitations): task A10.
