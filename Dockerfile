FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TESSERACT_CMD=/usr/bin/tesseract \
    OMP_THREAD_LIMIT=1

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng fonts-dejavu-core \
    && tesseract --version \
    && tesseract --list-langs | grep -Fx eng \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --system --create-home hireguard && chown hireguard /app && install -d -o hireguard -g hireguard /app/data
COPY server.py ./
COPY touchstone/ ./touchstone/
COPY samples/ ./samples/

USER hireguard
CMD ["sh", "-c", "exec uvicorn server:app --host 0.0.0.0 --port \"${PORT:-10000}\""]
