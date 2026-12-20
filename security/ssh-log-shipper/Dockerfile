FROM debian:trixie-slim
# upgrade : correctifs de securite Debian parus depuis l image de base (Trivy, 20/12/2026).
RUN apt-get update -qq && apt-get upgrade -y -qq && apt-get install -y -qq --no-install-recommends systemd \
    && rm -rf /var/lib/apt/lists/*
CMD ["sh", "-c", "journalctl -u ssh -f -n 0 -o short --no-pager >> /logs/ssh.log"]
