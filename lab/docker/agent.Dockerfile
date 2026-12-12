FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
ARG AGENT_NAME=web-01
ENV WAZUH_MANAGER=manager WAZUH_AGENT_NAME=${AGENT_NAME}

# 宿主机下好 deb 再 COPY；容器内直接访问 packages.wazuh.com 太慢。
COPY packages/wazuh-agent_4.14.11-1_amd64.deb /tmp/wazuh-agent.deb

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        openssh-server rsyslog procps iproute2 \
    && apt-get install -y --no-install-recommends /tmp/wazuh-agent.deb \
    && rm -rf /var/lib/apt/lists/* /tmp/wazuh-agent.deb

COPY agent/ossec.conf /var/ossec/etc/ossec.conf
COPY agent/entrypoint.sh /entrypoint.sh

RUN chmod +x /entrypoint.sh \
    && mkdir -p /run/sshd \
    && useradd -m -s /bin/bash lab \
    && echo 'lab:LabPass123!' | chpasswd \
    && echo 'root:RootPass123!' | chpasswd \
    && printf 'PasswordAuthentication yes\nPermitRootLogin yes\n' \
        > /etc/ssh/sshd_config.d/99-lab.conf

EXPOSE 22
CMD ["/entrypoint.sh"]
