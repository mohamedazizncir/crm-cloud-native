# Un seul Dockerfile pour les trois services : ils partagent leurs couches et diffèrent par SERVICE.
#   docker build --build-arg SERVICE=clients --build-arg VERSION=1.0.0 -t crm/clients-service:1.0.0 services/
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY commun/ .
ARG SERVICE
COPY ${SERVICE}/ .

ARG VERSION=dev
ENV VERSION=${VERSION}

USER 10001
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "10"]
