# One image for both processes (web and worker). Built by you, run on your server.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 mailroom
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
USER mailroom
EXPOSE 8000
# Migrations are run by the deploy step: `docker compose run --rm web alembic upgrade head`
CMD ["uvicorn", "mailroom_web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
