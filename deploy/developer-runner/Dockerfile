FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/nova-runner
COPY worker.py /opt/nova-runner/worker.py
RUN mkdir -p /developer-jobs/inbox /developer-jobs/outbox /tmp/nova-runner \
    && chmod 0555 /opt/nova-runner /opt/nova-runner/worker.py
# Root is retained only by the queue supervisor so it can drop untrusted jobs
# to uid/gid 65534 and protect the queue mount from the child process.
USER 0:0
ENTRYPOINT ["python", "-I", "-S", "/opt/nova-runner/worker.py"]
