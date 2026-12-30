# syntax=docker/dockerfile:1

FROM node:24-bookworm-slim AS frontend

WORKDIR /build
COPY web/package.json web/package-lock.json ./web/
RUN npm --prefix web ci

COPY web ./web
COPY src ./src
RUN npm --prefix web run build


FROM ghcr.io/astral-sh/uv:0.11.21 AS uv


FROM python:3.12-slim-bookworm AS environment

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_PROGRESS=1

COPY --from=uv /uv /uvx /bin/
WORKDIR /opt/meldfabric
COPY pyproject.toml uv.lock hatch.toml README.md LICENSE alembic.ini ./
COPY src ./src
COPY --from=frontend /build/src/meldfabric/management/static \
    ./src/meldfabric/management/static

RUN uv sync --frozen --no-dev --no-editable


FROM python:3.12-slim-bookworm AS runtime

ARG VERSION=dev
ARG VCS_REF=unknown

LABEL org.opencontainers.image.title="MeldFabric" \
      org.opencontainers.image.description="Configuration-driven runtime and control plane for Strands Agents" \
      org.opencontainers.image.source="https://github.com/uwa-lab/MeldFabric" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.licenses="Apache-2.0"

ENV HOME=/data \
    PATH=/opt/meldfabric/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --system --gid 10001 meldfabric \
    && useradd --system --uid 10001 --gid meldfabric --home-dir /data meldfabric \
    && mkdir -p /data \
    && chown meldfabric:meldfabric /data

COPY --from=environment /opt/meldfabric/.venv /opt/meldfabric/.venv

WORKDIR /data
USER meldfabric

VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=3)"]

ENTRYPOINT ["meldfabric", "serve"]
CMD ["--host", "0.0.0.0", "--port", "8000"]
