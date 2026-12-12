FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      openssh-client sshpass procps iproute2 \
    && rm -rf /var/lib/apt/lists/*

COPY attacks/ /attacks/
RUN chmod +x /attacks/*.sh

CMD ["sleep", "infinity"]
