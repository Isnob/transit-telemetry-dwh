FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/__init__.py src/config.py ./src/
COPY src/ingestion/__init__.py src/ingestion/produce_vehicles.py ./src/ingestion/
COPY certs/ ./certs/
COPY config/cities.yaml ./config/
