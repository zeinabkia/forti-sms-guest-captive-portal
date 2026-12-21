FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        freeradius \
        freeradius-postgresql \
        freeradius-utils \
        ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY clients-fw-lan.conf /etc/freeradius/3.0/clients-fw-lan.conf
COPY sites-enabled/default /etc/freeradius/3.0/sites-enabled/default
RUN printf "\n\$INCLUDE clients-fw-lan.conf\n" >> /etc/freeradius/3.0/clients.conf
COPY entrypoint.sh /entrypoint.sh

RUN chmod 755 /entrypoint.sh

EXPOSE 1812/udp
EXPOSE 1813/udp

ENTRYPOINT ["/entrypoint.sh"]
