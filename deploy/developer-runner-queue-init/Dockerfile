FROM alpine:3.21
RUN apk add --no-cache acl
COPY init.sh /usr/local/bin/nova-runner-queue-init
RUN chmod 0555 /usr/local/bin/nova-runner-queue-init
ENTRYPOINT ["/bin/sh", "/usr/local/bin/nova-runner-queue-init"]
