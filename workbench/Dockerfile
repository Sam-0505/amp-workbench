FROM node:24-alpine AS frontend
WORKDIR /build
COPY workbench/web/package*.json ./
RUN npm ci
COPY workbench/web/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY workbench/ /app/workbench/
RUN pip install --no-cache-dir --require-hashes -r /app/workbench/requirements.lock && pip install --no-cache-dir --no-deps /app/workbench
COPY --from=frontend /build/dist /app/web
ENV WORKBENCH_ROOT=/workspace WORKBENCH_WEB_DIST=/app/web PYTHONPATH=/workspace/src
CMD ["uvicorn", "amp_workbench.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8765"]
