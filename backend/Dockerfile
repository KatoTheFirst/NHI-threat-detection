FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/backend
RUN useradd --system --no-create-home app
COPY requirements.txt .
RUN pip install --root-user-action=ignore --require-hashes -r requirements.txt
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

FROM base AS test
COPY requirements-dev.txt .
RUN pip install --root-user-action=ignore --require-hashes -r requirements-dev.txt
COPY pyproject.toml ./
COPY tests ./tests
USER app
CMD ["pytest", "-p", "no:cacheprovider"]

FROM base AS runtime
USER app
EXPOSE 8000
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
