FROM python:3.12-slim
WORKDIR /app
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1 FASTEMBED_CACHE_PATH=/app/data/fastembed
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY pyproject.toml .
COPY src ./src
RUN pip install --no-cache-dir --no-deps -e .
COPY config ./config
COPY eval ./eval
COPY tools ./tools
EXPOSE 8000
# data/, config/, and reports/ are mounted volumes (see docker-compose.yml); the index is built on first start.
CMD ["uvicorn", "planner.api:app", "--host", "0.0.0.0", "--port", "8000"]
