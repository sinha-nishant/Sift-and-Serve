# The production image (spec §14): FastAPI, the built recipes web app and personal site, the Supabase
# migrations with the CLI that applies them (ops/migrate.sh), and the deploy scripts (ops/).
# Base images come from the ECR Public mirror of Docker's official images (no Docker Hub limits).

# 1. Build web/ with Node: the app (dist/) and the recipe page renderer (dist-server/main.js, one
# file with React in it, #82).
FROM public.ecr.aws/docker/library/node:22-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# 1b. Build site/, the personal site at /, with Node.
FROM public.ecr.aws/docker/library/node:22-slim AS site
WORKDIR /src/site
COPY site/package.json site/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY site/ ./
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

# 3. The Supabase CLI, which applies supabase/migrations in a one-off container from this image
# (spec §14, deploy step 2; ops/migrate.sh). Official release tarballs, pinned by checksum
# (from the release's checksums.txt). To upgrade, change the version and both checksums.
FROM public.ecr.aws/docker/library/python:3.13-slim AS supabase-cli
ARG TARGETARCH=amd64
ADD --checksum=sha256:bde26c74b368a8f564e931fd2094c1549405ed62e047e42238eb8e38a9fa869c \
    https://github.com/supabase/cli/releases/download/v3.5.0/supabase_3.5.0_linux_amd64.tar.gz \
    /tmp/supabase_amd64.tar.gz
ADD --checksum=sha256:d2f9dff3c7f26f90f886df4ea5d9c3db49a9695a4df9a43c3582542c8c5187b8 \
    https://github.com/supabase/cli/releases/download/v3.5.0/supabase_3.5.0_linux_arm64.tar.gz \
    /tmp/supabase_arm64.tar.gz
RUN tar -xzf "/tmp/supabase_${TARGETARCH}.tar.gz" -C /usr/local/bin supabase \
 && supabase --version

# 4. The runtime: slim Python, the virtualenv, web/dist and site/dist, run as a non-root user,
# plus Node and the renderer, which `python -m recipes_api.serve` runs as a second process
# (#82, spec §14).
FROM public.ecr.aws/docker/library/python:3.13-slim
# The same uid/gid as the server's `recipes` user (ops/setup-server.sh), which owns .env and
# can read the certificate copy.
RUN groupadd --gid 10001 recipes \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin recipes
COPY --from=api /app/.venv /app/.venv
COPY --from=web /src/web/dist /app/web/dist
COPY --from=web /src/web/dist-server /app/web/renderer
# Node's own binary from the web stage (it needs only glibc and libstdc++, which Debian's apt
# already brings); the build fails here if it can't run.
COPY --from=web /usr/local/bin/node /usr/local/bin/node
# The bundle is an ES module; with no web/package.json here to say so, this one does. The
# build fails here if Node can't run or can't parse it.
RUN echo '{"type": "module"}' > /app/web/renderer/package.json \
 && node --version \
 && node --check /app/web/renderer/main.js
COPY --from=site /src/site/dist /app/site/dist
COPY --from=supabase-cli /usr/local/bin/supabase /usr/local/bin/supabase
COPY supabase/config.jsonc supabase/apply-migrations.sh /app/supabase/
COPY supabase/migrations /app/supabase/migrations
# The server scripts, so each commit deploys with its own (infra/deploy.yaml copies them out).
COPY ops/ /app/ops/
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WEB_DIST_DIR=/app/web/dist \
    RENDERER_SCRIPT=/app/web/renderer/main.js \
    RENDERER_SOCKET=/tmp/recipes-renderer.sock \
    SITE_DIST_DIR=/app/site/dist \
    ACME_WEBROOT=/acme \
    TLS_CERT_FILE=/tls/fullchain.pem \
    TLS_KEY_FILE=/tls/privkey.pem \
    HTTPS_PORT=8443 \
    HTTP_PORT=8080
USER recipes:recipes
EXPOSE 8080 8443
CMD ["python", "-m", "recipes_api.serve"]
