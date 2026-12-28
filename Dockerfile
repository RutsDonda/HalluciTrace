FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --create-home --uid 1000 app \
    && mkdir /app \
    && chown app:app /app
WORKDIR /app

COPY --chown=app:app pyproject.toml README.md ./
COPY --chown=app:app src ./src
COPY --chown=app:app eval ./eval
COPY --chown=app:app tests ./tests

# Only the dev extra: no datasets, lettucedetect or torch in this image.
RUN pip install ".[dev]"

USER app
CMD ["pytest"]
