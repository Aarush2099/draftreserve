FROM python:3.12-slim

WORKDIR /app

COPY LICENSE README.md ./
COPY src ./src
COPY fixtures/synthetic_rosters_01.json fixtures/synthetic_rosters_02.json ./fixtures/

ENV PYTHONUNBUFFERED=1
EXPOSE 8080

CMD ["python", "-m", "src.web.server", "--host", "0.0.0.0"]
