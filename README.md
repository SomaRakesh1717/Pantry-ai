# Pantry AI

Pantry AI is an Indian recipe RAG application with pantry and estimated-expiry tracking. The production path uses FastAPI, PostgreSQL with pgvector, per-account records, password hashing, signed HTTP-only sessions, and local embeddings and optional Gemini chat. Its interface follows the supplied Stitch project **18257278936294725996**.

## Production setup on Windows

1. Install and start Docker Desktop.
2. Copy `.env.example` to `.env`.
3. Replace `POSTGRES_PASSWORD` and `APP_SECRET` with long random values. PowerShell can generate a secret with:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

4. Start the application with `start-production.bat`, or run:

   ```powershell
   docker compose up --build
   ```

5. Open [http://localhost:8000](http://localhost:8000) and create an account. Pantry, shopping, and chat history are scoped to that account.

The compose setup runs PostgreSQL + pgvector, the API/UI container, and scheduled database backups. Keep `.env` private. For a public deployment, put the app behind a TLS reverse proxy, set `SECURE_COOKIES=true`, and set `APP_ORIGINS` to the exact HTTPS site origin. Store secrets in the hosting provider's secret manager.

## AI configuration

Both backends build and search recipe vectors locally. For optional Gemini replies, set the following in the project-root `.env`:

```dotenv
GEMINI_API_KEY=your-google-ai-studio-key
GEMINI_MODEL=gemini-3.5-flash-lite
```

The local app reads saved Gemini settings on the next chat request. For Docker, recreate the Compose app with `docker compose up -d --build app`. With a blank key, chat runs locally. When configured, the backend sends the question, recent chat turns, and matched recipe details (including pantry quantity checks) to Gemini. Serving calculations and numbered recipe follow-ups run locally.

When Gemini returns HTTP 429, the same request gets a local recipe answer. The server pauses Gemini calls for the retry delay in seconds, or one minute by default, then tries again on a later question. Timeouts and unavailable models also return local answers. Free-tier availability and limits depend on the Google project and model.

## Local prototype mode

`start.bat` runs the original dependency-free SQLite prototype using `python backend/server.py`. This mode is useful for a quick preview. Use `start-production.bat` for the PostgreSQL, account-based app.

## Main production endpoints

- `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/me`
- `GET|POST /api/pantry`, `PATCH|DELETE /api/pantry/{id}`
- `GET /api/recipes?q=&limit=`
- `POST /api/chat`
- `GET|POST /api/shopping-list`, `PATCH|DELETE /api/shopping-list/{id}`
- `GET /api/health`

The recipe dataset is [data/recipes.json](data/recipes.json) and contains 50 Indian recipes with ingredients, quantities, steps, cuisine, diet labels, servings, and prep times.
