FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY certs/ ./certs/

CMD ["python", "-u", "-m", "src.ingestion.produce_vehicles"]
