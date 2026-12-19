FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/__init__.py src/config.py src/produce_vehicles.py ./src/
COPY certs/ ./certs/
COPY config/cities.yaml ./config/
