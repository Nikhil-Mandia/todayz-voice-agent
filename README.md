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

- Path example: `/var/www/todayz-voice`
- Port: `5050`
- `TODAYZ_API_URL=https://api.todayz.in/api/v1`
- See `deploy/todayz-voice.service` for systemd
- Nginx: proxy `voice.todayz.in` ? `127.0.0.1:5050`

Frontend: `VITE_VOICE_URL=https://voice.todayz.in`
