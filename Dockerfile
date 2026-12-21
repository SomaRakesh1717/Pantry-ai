FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY data/recipes.json ./data/recipes.json
COPY frontend ./frontend
RUN useradd --create-home --uid 10001 pantry && chown -R pantry:pantry /app
USER pantry
EXPOSE 8000
COPY alembic.ini ./alembic.ini
CMD ["sh", "-c", "alembic upgrade head && uvicorn backend.production:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
