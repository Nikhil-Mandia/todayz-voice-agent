# TodayZ Voice Agent

Python FastAPI service for the shop assistant. Separate from the Node backend.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# TODAYZ_API_URL=http://localhost:5000/api/v1
uvicorn app:app --reload --port 5050
```

## Production (AWS EC2)

- Path: `/var/www/todayz-voice`
- Port: `5050` (localhost only)
- `TODAYZ_API_URL=https://api.todayz.in/api/v1`
- systemd: `deploy/todayz-voice.service`
- Nginx on `api.todayz.in`: `location /voice/` → `127.0.0.1:5050/`
  (does not change Node `location /` → `:5000`)

Public URL: `https://api.todayz.in/voice/`  
Frontend: `VITE_VOICE_URL=https://api.todayz.in/voice`

## CI/CD

On push to `main`, `.github/workflows/deploy.yml` SSHs to EC2 and restarts
**only** `todayz-voice` (never `pm2` / Node).

Repo secrets (same values as `todayz_backend` is fine):

- `EC2_HOST`
- `EC2_USER`
- `EC2_SSH_KEY`
