# Build the React app, then serve it and the API from one small Python image (standard library plus py_webauthn).
FROM node:24-alpine AS web
WORKDIR /web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm run build

# rclone for filehub (backend/filehub.py): the pinned 1.75.2 source (SHA256 from its release), built
# with the Go 1.27.3 toolchain, golang.org/x/net 0.62.0 and klauspost/compress 1.20.3. The published
# 1.75.2 binary carries HIGH CVEs (crypto/x509 in Go 1.26.9, x/net/html, and zstd DoS CVE-2026-116591 in
# compress 1.19.2, the version rclone 1.76.1 moved past) that fail the image scan; bump these together.
FROM golang:1.27.3-alpine AS rclone
ARG RCLONE_VERSION=1.75.2
ARG RCLONE_SRC_SHA256=fa64537e7276196310dbb0bcea6330f03b40e5790197b88f14cce6a19f40eb67
RUN apk add --no-cache git >/dev/null && \
    wget -q -O /tmp/src.tgz "https://downloads.rclone.org/v${RCLONE_VERSION}/rclone-v${RCLONE_VERSION}.tar.gz" && \
    echo "${RCLONE_SRC_SHA256}  /tmp/src.tgz" | sha256sum -c - && \
    mkdir /src && tar -xzf /tmp/src.tgz -C /src --strip-components=1
WORKDIR /src
RUN go get golang.org/x/net@v0.62.0 github.com/klauspost/compress@v1.20.3 && \
    CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -X github.com/rclone/rclone/fs.Version=v${RCLONE_VERSION}" -o /out/rclone . && \
    /out/rclone version | head -1

FROM python:3.13-alpine
# The backend uses the standard library and, for admin-mode passkeys, py_webauthn (pinned with hashes in
# backend/requirements.txt). After installing it, drop pip, setuptools and their vendored packages
# (msgpack, urllib3, …), which only add CVEs to the image. apk upgrade takes Alpine fixes published
# after the base image was built (busybox and openssl HIGH CVEs blocked the 2026-12-06 deploy).
COPY backend/requirements.txt /tmp/requirements.txt
RUN python3 -m pip install -q --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements.txt && \
    python3 -c "import webauthn" && rm /tmp/requirements.txt
RUN python3 -m pip uninstall -y -q pip setuptools wheel 2>/dev/null; \
    rm -rf /usr/local/lib/python3.*/ensurepip /usr/local/lib/python3.*/site-packages/pip* \
           /usr/local/lib/python3.*/site-packages/setuptools* /usr/local/bin/pip* && \
    apk upgrade --no-cache && apk add --no-cache tzdata && \
    adduser -D -u 10001 app
WORKDIR /app
COPY backend/ ./backend/
COPY --from=web /web/dist ./web/dist
COPY --from=rclone /out/rclone /usr/local/bin/rclone
USER 10001
ENV PORT=8080 STATIC_DIR=/app/web/dist PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python3", "backend/app.py"]
