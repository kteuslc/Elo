FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && groupadd --system --gid 10001 elo \
    && useradd --system --uid 10001 --gid elo --home /app elo
COPY tests /app/tests
USER elo
EXPOSE 9071
CMD ["python", "-m", "elo.cli", "serve"]
