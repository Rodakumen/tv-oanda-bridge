FROM python:3.14-slim

WORKDIR /app

COPY . .

RUN pip install --no-cache-dir .

RUN useradd --create-home --shell /bin/bash appuser
RUN mkdir -p /data && chown -R appuser:appuser /data
USER appuser

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]