# FinX

React + Vite frontend with a FastAPI backend and Supabase transaction storage.
The browser only calls the backend; Supabase and LLM credentials stay on the
backend.

## Run locally

1. In `backend`, create `.env` and set `SUPABASE_URL` and
   `SUPABASE_SERVICE_KEY`. `LLM_API_KEY` is optional; the finance APIs and
   Python what-if calculations still work without it. The Supabase
   `transactions` table must exist.
2. Install and start the API:

   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   uvicorn main:app --reload --port 8000
   ```

3. In a second terminal, set up and start the frontend:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

   Set `VITE_API_URL` in `frontend/.env.local` if the API is not at
   `http://localhost:8000`.

## Checks

Run these from their respective package directories:

```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest -v
```

```powershell
cd frontend
npm ci
npm run build
npm run lint
npm test
```

## Deployment

### Render API

1. Create a Render Blueprint from this repository and select `render.yaml`, or
   create a Python web service with root directory `backend`, build command
   `pip install -r requirements.txt`, and start command
   `uvicorn main:app --host 0.0.0.0 --port $PORT`.
2. Set `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, and `FRONTEND_ORIGINS` in the
   Render service environment. Set `FRONTEND_ORIGINS` to the exact deployed
   Vercel origin, such as `https://your-app.vercel.app`. Add `LLM_API_KEY`,
   `LLM_BASE_URL`, and `LLM_MODEL` to enable AI features. Store secrets only in
   Render's environment settings; never in frontend variables.
3. Deploy and verify `https://<render-service>.onrender.com/api/health`.

### Vercel frontend

1. Import the repository in Vercel and set the project root to `frontend`.
   The build command is `npm run build` and the output directory is `dist`.
2. Add the environment variable `VITE_API_URL` with the deployed Render API
   origin, without a trailing slash (for example,
   `https://your-api.onrender.com`).
3. Deploy, then update the Render `FRONTEND_ORIGINS` value to the production
   Vercel origin and redeploy/restart the API.

The backend's CORS allowlist defaults to the local Vite origins. Configure
`FRONTEND_ORIGINS` in Render for production; it accepts comma-separated exact
origins.
