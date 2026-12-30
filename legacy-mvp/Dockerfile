FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --uid 10001 -m starplus && install -d -o starplus -g starplus -m 0700 /var/lib/starplus
COPY requirements*.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt -r requirements-app.txt -r requirements-storage.txt
COPY requirements-migrations.in ./
RUN python -m pip install --no-cache-dir -r requirements-migrations.in
COPY *.py ./
COPY web/ ./web/
COPY migrations/ ./migrations/
COPY prompts/ ./prompts/
COPY examples.json benchmark.json ./
USER starplus
CMD ["python","-m","uvicorn","server:app","--host","0.0.0.0","--port","8000","--workers","2","--proxy-headers","--forwarded-allow-ips","*","--no-access-log"]
