FROM node:20-bookworm-slim AS frontend-build

WORKDIR /app/frontend
RUN corepack enable
COPY frontend/package.json ./
RUN yarn install --non-interactive
COPY frontend/ ./
ARG REACT_APP_BACKEND_URL=
ENV REACT_APP_BACKEND_URL=${REACT_APP_BACKEND_URL}
RUN CI=false yarn build

FROM python:3.11-slim

WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ ./backend/
COPY --from=frontend-build /app/frontend/build ./frontend-build

WORKDIR /app/backend
ENV FRONTEND_BUILD_DIR=/app/frontend-build \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

CMD ["sh", "-c", "exec uvicorn server:app --host 0.0.0.0 --port ${PORT:-8000}"]
