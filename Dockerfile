FROM python:3.12-slim

# Do not write .pyc files; print logs straight away
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install runtime dependencies first so Docker can cache this layer
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY streamwatch.py ontario.py ./
COPY static/ static/

# Readings are saved in a SQLite file, so they survive a crash or restart.
# Mount a volume on /data to also keep them when the container is removed.
ENV STREAMWATCH_DB=/data/streamwatch.db

# Run as a non-root user that can write to /data
RUN useradd --create-home appuser \
    && mkdir /data \
    && chown appuser /data
USER appuser

EXPOSE 8000

CMD ["uvicorn", "streamwatch:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
