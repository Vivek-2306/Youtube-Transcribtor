FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PYTHONUNBUFFERED=1
WORKDIR /srv/backend
COPY backend/requirements.txt ./
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && pip install --no-cache-dir -r requirements.txt && playwright install --with-deps chromium
COPY backend/ ./
COPY --from=web /web/dist /srv/frontend/dist
COPY --from=web /web/node_modules/mermaid/dist/mermaid.min.js /srv/frontend/node_modules/mermaid/dist/mermaid.min.js
RUN useradd --create-home app
USER app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
