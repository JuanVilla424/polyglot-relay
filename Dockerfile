FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml CHANGELOG.md ./

RUN pip install --no-cache-dir poetry==2.4.1 \
    && poetry config virtualenvs.create false \
    && poetry lock \
    && poetry install --no-interaction --no-ansi --only main,discord --no-root

COPY core ./core
COPY app ./app

RUN useradd --create-home botuser \
    && mkdir -p /app/data \
    && chown -R botuser:botuser /app

USER botuser

EXPOSE 8080

CMD ["python", "-m", "app.main"]
