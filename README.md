# CampusConnect AI Backend (Full Version)

Features:
- Flask API with AI Chat (LLaMA-4 Maverick via OpenRouter)
- PDF upload + AI instruction
- SQLite for chat history
- Voice-to-text placeholder

## Endpoints:
- POST /chat
- POST /pdf-chat
- POST /voice

## Deploy on Railway:
- Set OPENROUTER_API_KEY in environment variables
- Run: gunicorn app:app
