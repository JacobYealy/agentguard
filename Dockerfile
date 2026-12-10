FROM python:3.12-slim-trixie AS base
# The upstream Python image can lag published Debian security updates.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

FROM base AS builder
WORKDIR /src
COPY pyproject.toml README.md ./
COPY agentguard/ ./agentguard/
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir '.[oidc]'

FROM base
ENV PATH="/opt/venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY lab/init_lab.py lab/compose_lab.py ./lab/
COPY logging.json ./
# A fresh Docker volume copies these directories and their ownership.
RUN install -d -m 0700 -o 1000 -g 0 /var/lib/agentguard/realm /var/lib/agentguard/policy \
        /var/lib/agentguard/signing /var/lib/agentguard/verification \
    && touch /var/lib/agentguard/realm/.volume-seed /var/lib/agentguard/policy/.volume-seed \
        /var/lib/agentguard/signing/.volume-seed /var/lib/agentguard/verification/.volume-seed
USER 1000:0
CMD ["python", "-m", "uvicorn", "agentguard.compose:create_compose_app", "--factory", "--host", "0.0.0.0", "--log-config", "logging.json", "--no-access-log"]
