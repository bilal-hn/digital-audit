FROM node:24-bookworm-slim AS dashboard
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/digital_audit ./digital_audit
COPY --from=dashboard /build/dist ./frontend/dist
ENV AUDIT_WEB_DIST=/app/frontend/dist
RUN useradd --system --no-create-home audit
USER audit
CMD ["uvicorn", "digital_audit.api:app", "--host", "0.0.0.0", "--port", "8000"]
