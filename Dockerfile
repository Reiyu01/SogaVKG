# SogaVKG: one image serving the React frontend and the FastAPI backend
# from the same origin. Used by render.yaml and any Docker host.

FROM node:22-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# Empty API base URL = same origin as the page.
ENV VITE_API_BASE_URL=
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SOGAVKG_FRONTEND_DIST=/app/frontend/dist
WORKDIR /app
COPY backend/requirements.lock.txt backend/requirements.lock.txt
RUN pip install --no-cache-dir --require-hashes -r backend/requirements.lock.txt
COPY backend/ backend/
COPY semantic/ semantic/
COPY --from=frontend /src/frontend/dist frontend/dist
COPY deploy/start.sh /app/start.sh
RUN chmod +x /app/start.sh
WORKDIR /app/backend
EXPOSE 8000
CMD ["/app/start.sh"]
