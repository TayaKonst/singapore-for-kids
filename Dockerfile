FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends cron && rm -rf /var/lib/apt/lists/*

RUN pip install uv

COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev

COPY . .

RUN mkdir -p data logs

# Install crontab
COPY crontab /etc/cron.d/sgkids
RUN chmod 0644 /etc/cron.d/sgkids && crontab /etc/cron.d/sgkids

# Ensure logs file exists for tail
RUN touch /app/logs/cron.log

CMD ["sh", "-c", "cron && tail -f /app/logs/cron.log"]
