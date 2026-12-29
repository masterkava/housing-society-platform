# One image for every backend process. The command decides which one runs.
# Build from the repository root: docker build -f infrastructure/docker/backend.Dockerfile backend

FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS build
WORKDIR /srv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN pip install --no-cache-dir --disable-pip-version-check uv==0.11.32
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
WORKDIR /srv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# The running image installs nothing. pip would only add its bundled libraries to the attack surface.
RUN rm -rf /usr/local/bin/pip* /usr/local/lib/python3.14/ensurepip /usr/local/lib/python3.14/site-packages/pip* \
    && useradd --system --uid 10001 --no-create-home hsp
COPY --from=build /opt/venv /opt/venv
COPY . .
USER 10001
EXPOSE 8000
CMD ["uvicorn", "app.entrypoints.api:build", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
