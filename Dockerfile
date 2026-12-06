# The production image (spec §14): FastAPI plus the built recipes web app.
# Base images come from the ECR Public mirror of Docker's official images (no Docker Hub limits).

# 1. Build web/ with Node.
FROM public.ecr.aws/docker/library/node:22-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# 2. Install api/ and its packages into a virtualenv with uv.
FROM public.ecr.aws/docker/library/python:3.13-slim AS api
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY api/src ./src
RUN uv sync --locked --no-dev --no-editable

# 3. The runtime: slim Python, the virtualenv and web/dist, run as a non-root user.
FROM public.ecr.aws/docker/library/python:3.13-slim
# The same uid/gid as the server's `recipes` user (ops/setup-server.sh), which owns .env and
# can read the certificate copy.
RUN groupadd --gid 10001 recipes \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin recipes
COPY --from=api /app/.venv /app/.venv
COPY --from=web /src/web/dist /app/web/dist
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WEB_DIST_DIR=/app/web/dist \
    ACME_WEBROOT=/acme \
    TLS_CERT_FILE=/tls/fullchain.pem \
    TLS_KEY_FILE=/tls/privkey.pem \
    HTTPS_PORT=8443 \
    HTTP_PORT=8080
USER recipes:recipes
EXPOSE 8080 8443
CMD ["python", "-m", "recipes_api.serve"]
