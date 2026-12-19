# Vision Hack

Boilerplate for the Lenskart Vision Hack.

- `frontend/`: Next.js 16, Tailwind v4, shadcn/ui (all components in `src/components/ui`), TanStack Query.
- `backend/`: FastAPI, Supabase, Anthropic via LangChain + LangGraph, Langfuse tracing.

## Setup

```bash
# backend (needs uv)
cd backend
cp .env.example .env   # fill in keys
uv sync
uv run fastapi dev app/main.py --port 8000

# frontend (needs pnpm)
cd frontend
cp .env.example .env.local
pnpm install
pnpm dev
```

Open http://localhost:3000.
The header badges show which services the backend sees as configured.

## API

- `GET /api/health`: status plus which of Anthropic, Supabase and Langfuse are configured.
- `POST /api/chat` (multipart form: `message`, plus up to 4 `images` of JPEG, PNG, WebP or GIF, 5 MB each) streams the reply from the LangGraph graph in `backend/app/agent.py` as Server-Sent Events.

Try it from the terminal:

```bash
curl -N http://localhost:8000/api/chat -F message="Describe this" -F images=@photo.jpg
```

Interactive docs: http://localhost:8000/docs.

## Where to add things

- New endpoints: `backend/app/main.py`.
- Agent logic (nodes, tools, edges): `backend/app/agent.py`.
- Database: `get_supabase()` in `backend/app/db.py` (uses the service role key, so keep it server-side only).
- Frontend API calls: add to `api` in `frontend/src/lib/api.ts`, then use `useQuery` / `useMutation`.

## Streaming (reusable)

Every streaming endpoint uses the same three pieces:

1. Backend: return `sse_response(gen)` from `backend/app/streaming.py`.
   `gen` is any async generator: yield a `str` to stream text, or a dict such as `{"type": "status", "step": "searching"}` for a custom event.
   Errors raised inside it reach the client as an `error` event.
2. Frontend: `streamEvents(path, init)` in `frontend/src/lib/api.ts` POSTs and yields each event.
3. React: `useStream(onEvent?)` in `frontend/src/hooks/use-stream.ts` gives `{ text, error, isStreaming, start, stop }`.
   Custom events go to `onEvent`.

```tsx
const reply = useStream();
reply.start((signal) => streamEvents("/api/your-endpoint", { body: formData, signal }));
```

Render streamed markdown with `<Streamdown isAnimating={reply.isStreaming}>{reply.text}</Streamdown>`.

## Deploy

### Backend: DigitalOcean App Platform

1. Push this repo to GitHub.
2. In App Platform, create an app from the repo and set **Source directory** to `backend`.
   It builds `backend/Dockerfile` and listens on port 8080.
3. Add the variables from `backend/.env.example` as encrypted environment variables.
   Set `CORS_ORIGINS` to the Vercel URL, for example `https://vision-hack.vercel.app` (comma-separate several).
4. Set the health check path to `/api/health`.

### Frontend: Vercel

1. Import the repo and set **Root Directory** to `frontend`.
2. Add `NEXT_PUBLIC_API_URL` with the App Platform URL, for example `https://vision-hack-api-xxxxx.ondigitalocean.app`.
   It is baked in at build time, so redeploy after changing it.

Each Vercel preview deploy has its own URL, and it can only call the API if that URL is in `CORS_ORIGINS`.

## Checks

```bash
cd backend && uv run pytest
cd frontend && pnpm lint && pnpm build
```
