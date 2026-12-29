FROM python:3.13-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Warsaw

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY config.py models.py time_reference.py market_data.py analytics.py collector.py app.py ./
COPY templates/ ./templates/

EXPOSE 5050
CMD ["python", "-B", "app.py"]
