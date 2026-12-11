#!/usr/bin/env bash
# The whole CI, identical locally (pre-push hook) and on Forgejo Actions: backend tests, typecheck and
# production build, and (locally, CI_DOCKER=1) the Docker image. Exits non-zero on any failure.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
step() { printf '\n\033[1;35m▶ %s\033[0m\n' "$*"; }

step "backend tests"
# The backend's one dependency (backend/requirements.txt), on the image's Python; uv keeps it out of the system.
PY=(python3)
if command -v uv >/dev/null; then
  PY=(uv run -q --no-project --python 3.13 --with-requirements backend/requirements.txt python)
fi
"${PY[@]}" -c "import webauthn" 2>/dev/null || { echo "backend tests need py_webauthn: install uv, or pip install -r backend/requirements.txt"; exit 1; }
"${PY[@]}" -m unittest discover -s backend -p "test_*.py"

step "web: install, typecheck, build"
(cd web && pnpm install --frozen-lockfile --silent && pnpm run build)

step "web: unit tests"
(cd web && pnpm test)

if [ "${CI_DOCKER:-1}" = "1" ] && command -v docker >/dev/null && docker info >/dev/null 2>&1; then
  step "docker image"
  docker build -q -t homelab-dashboard:ci . >/dev/null
fi
step "CI passed"
