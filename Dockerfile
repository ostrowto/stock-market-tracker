FROM python:3.13-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Warsaw

RUN apt-get update && apt-get install -y --no-install-recommends g++ && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY cpp/ ./cpp/
RUN g++ -O3 -std=c++20 -Wall -Wextra cpp/candle_engine.cpp -o cpp/candle_engine && \
    g++ -O3 -std=c++20 -Wall -Wextra cpp/hourly_analyzer_cli.cpp -o cpp/hourly_analyzer

COPY config.py models.py time_reference.py market_data.py analytics.py strategies.py collector.py emailer.py cpp_forecast.py hourly_discovery.py pattern_monitor.py pattern_alerts.py zigzag_scanner.py app.py ./
COPY templates/ ./templates/
COPY static/ ./static/

EXPOSE 5050
CMD ["python", "-B", "app.py"]
