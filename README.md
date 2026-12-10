# FVG Trader

FVG Trader is a React frontend and FastAPI backend packaged as one Railway service.

## Deploy on Railway

Create a Railway project from this repository and deploy from the repository root. The root `Dockerfile` builds the frontend and backend together; `railway.json` configures the `/health` deployment check.

Before deploying, configure these service variables in Railway:

- `MONGO_URL`: MongoDB connection string
- `DB_NAME`: database name
- `JWT_SECRET`: long, random signing secret
- `ADMIN_EMAIL` and `ADMIN_PASSWORD`: initial administrator credentials

Set optional integration secrets (such as `EMERGENT_LLM_KEY`, Telegram, broker, or billing credentials) in Railway only if those features are enabled. Generate a public domain for the service after it becomes healthy; the frontend and `/api` endpoints use the same origin.
