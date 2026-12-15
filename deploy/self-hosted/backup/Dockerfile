FROM postgres:16-alpine

RUN apk add --no-cache age \
    && addgroup -S -g 10001 nova

COPY backup.sh /usr/local/bin/nova-backup.sh
RUN chmod 0750 /usr/local/bin/nova-backup.sh \
    && mkdir -p /backups \
    && chmod 0700 /backups

COPY crontab /etc/crontabs/root
RUN chmod 0600 /etc/crontabs/root

ENTRYPOINT ["/bin/sh", "-c", "/usr/local/bin/nova-backup.sh && exec crond -f -l 2"]
