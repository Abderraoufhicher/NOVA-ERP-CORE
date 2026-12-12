FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /opt/nova-connector
COPY agent.py ./agent.py

RUN addgroup -S -g 10001 nova \
    && adduser -S -D -H -u 10001 -G nova nova

USER 10001:10001
ENTRYPOINT ["python", "/opt/nova-connector/agent.py"]
