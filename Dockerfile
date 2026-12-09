FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ORT_DISABLE_TELEMETRY=1
WORKDIR /app
COPY requirements-models.txt .
COPY --chown=10001:10001 models/ ./models/
RUN if [ -f models/minilm.onnx ]; then pip install --no-cache-dir -r requirements-models.txt; fi
COPY --chown=10001:10001 findery/ ./findery/
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["sh", "-c", "if [ -f /app/models/minilm.onnx ]; then export FINDERY_MODELS=/app/models; fi; exec python -m findery --cloud-demo"]
