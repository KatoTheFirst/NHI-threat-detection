FROM python:3.12-slim-bookworm AS lab
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/lab
COPY requirements.txt .
RUN pip install --root-user-action=ignore --require-hashes -r requirements.txt
COPY *.py template.yaml ./
ENTRYPOINT ["python", "lab.py"]

FROM lab AS test
COPY requirements-dev.txt .
RUN pip install --root-user-action=ignore --require-hashes -r requirements-dev.txt
COPY pyproject.toml ./
COPY tests ./tests
ENTRYPOINT []
CMD ["sh", "-c", "python template.py > /tmp/template.json && cfn-lint /tmp/template.json && ruff check --no-cache . && ruff format --no-cache --check . && pytest -p no:cacheprovider"]
