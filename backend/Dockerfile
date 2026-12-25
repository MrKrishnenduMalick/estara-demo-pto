FROM python:3.12-slim
# Tesseract reads scanned documents: English, Hindi and Bengali. libsndfile and libgomp are used by the voice libraries.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-hin tesseract-ocr-ben libsndfile1 libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini pyproject.toml ./
COPY migrations ./migrations
COPY estara ./estara
COPY samples ./samples
RUN useradd --create-home app && mkdir -p /app/data && chown app /app/data
USER app
# Run migrations, initialize the demo, then start the API. Keep this in the image
# so Render does not need to parse a compound Docker Command override.
CMD ["sh", "-c", "alembic upgrade head && python -m estara.demo ensure && exec uvicorn estara.entrypoints.api:app --host 0.0.0.0 --port ${PORT:-8000} --no-proxy-headers"]
