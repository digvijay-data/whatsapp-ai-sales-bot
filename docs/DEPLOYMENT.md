# Deployment

## Live demo on Streamlit Community Cloud (free, no WhatsApp needed)

1. Go to [share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
2. *Create app* > repository `digvijay-data/whatsapp-ai-sales-bot`, branch `main`, main file `app/streamlit_app.py`.
3. Advanced settings: Python 3.12. No secrets are needed (demo mode). Optionally add `ANTHROPIC_API_KEY` to try
   Claude answers.
4. Use the app URL `whatsapp-ai-sales-bot.streamlit.app`. On first start it simulates 300 customers (about 15 s).

## Production (webhook + Postgres + dashboard)

```bash
cp .env.example .env      # fill in WhatsApp keys, WABOT_MODE=live, ADMIN_API_KEY
docker compose up -d --build
```

- API on port 8000 (`/webhook`, `/api/*`, `/docs`), dashboard on 8501. Put both behind HTTPS.
- Schedule `POST /api/jobs/cart-reminders` with header `X-Admin-Key` every 30 minutes (cron, Cloud Scheduler).
- Uvicorn runs one process; add `--workers 4` for more traffic. All state is in Postgres, so workers scale out.
