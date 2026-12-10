FROM docker.io/library/debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends openssh-server openssh-client \
    && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* \
    && useradd --system --user-group --no-create-home --home-dir / --shell /usr/sbin/nologin --password '*' seedbox-files \
    && install -d -m 0755 /run/sshd /srv/sftp/seedbox/complete /etc/ssh/seedbox-files
COPY 00-seedbox-sftp.conf /etc/ssh/sshd_config.d/
