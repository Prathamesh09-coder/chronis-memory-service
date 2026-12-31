FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --uid 10001 --create-home chronis \
    && mkdir /audit && chown chronis:chronis /audit
COPY app app
COPY scripts scripts
COPY alembic.ini .
COPY migrations migrations
USER chronis
CMD ["sh", "-ec", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]

FROM runtime AS tests
USER root
COPY requirements-test.txt .
RUN python -m pip install --no-cache-dir -r requirements-test.txt
COPY pytest.ini .
COPY tests tests
USER chronis
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM runtime AS app
