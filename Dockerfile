# Build the React app, then serve it and the API from one small Python image (standard library only).
FROM node:24-alpine AS web
WORKDIR /web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm run build

FROM python:3.13-alpine
RUN adduser -D -u 10001 app
WORKDIR /app
COPY backend/ ./backend/
COPY --from=web /web/dist ./web/dist
USER 10001
ENV PORT=8080 STATIC_DIR=/app/web/dist PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python3", "backend/app.py"]
