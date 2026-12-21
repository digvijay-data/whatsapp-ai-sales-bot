FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY wabot ./wabot
COPY app ./app
COPY eval ./eval

RUN useradd --create-home bot && mkdir -p /app/data && chown -R bot /app
USER bot

EXPOSE 8000
CMD ["uvicorn", "wabot.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
