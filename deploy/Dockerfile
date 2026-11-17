# One image for both processes (web and worker). Built by you, run on your server.
FROM python:3.11-slim
# pg_dump/pg_restore must match the server (postgres:16): take the client from the PostgreSQL apt repository.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gnupg lsb-release \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt $(lsb_release -cs)-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 mailroom \
    && mkdir /backups /state && chown mailroom /backups /state
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
USER mailroom
EXPOSE 8000
# Migrations are run by the deploy step: `docker compose run --rm web alembic upgrade head`
CMD ["uvicorn", "mailroom_web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
