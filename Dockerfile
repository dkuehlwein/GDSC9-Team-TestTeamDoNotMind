# GDSC 2026 ocean protection gap tool: one container serving the API, MCP (/mcp), the
# release files (/tiles, /stac) and the UI (/). Build context MUST be the repo root:
#
#   docker build -t gdsc-ocean .
#
# Stage 1 builds frontend/dist (Vite). Stage 2 is the Python server: no geopandas, the
# release is baked in at /app/release (never /app/data/processed: the EFS mount hides it).

FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/ ./
RUN if [ -f package.json ]; then \
      npm ci --no-audit --no-fund && npm run build; \
    elif [ -f index.html ]; then \
      mkdir -p /tmp/dist && cp -r ./* /tmp/dist/ && mv /tmp/dist ./dist; \
    else \
      mkdir -p dist; \
    fi

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    RELEASE_DIR=/app/release \
    PORT=8080 \
    PUBLIC_BASE_URL=https://d31hwvaa0dwkwk.cloudfront.net
WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend ./backend
COPY ocean_core ./ocean_core
COPY release ./release
COPY --from=ui /ui/dist ./frontend/dist

EXPOSE 8080
# One worker (512 MB task). Keep-alive above the ALB's 60 s idle timeout avoids 502s.
CMD ["sh", "-c", "exec uvicorn backend.api.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 75"]
