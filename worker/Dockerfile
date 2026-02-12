# Prefect Worker - Enhanced Edition
ARG PREFECT_VERSION=3-python3.11
FROM prefecthq/prefect:${PREFECT_VERSION}

LABEL maintainer="AI Stack Team"
LABEL version="5.5-enhanced-v4"
LABEL description="Prefect Worker with Docker CLI and enhanced security"

WORKDIR /opt/prefect

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      procps ca-certificates curl gnupg lsb-release && \
    mkdir -p /etc/apt/keyrings && \
    curl -fsSL https://download.docker.com/linux/debian/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian $(lsb_release -cs) stable" | \
      tee /etc/apt/sources.list.d/docker.list > /dev/null && \
    apt-get update && \
    apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_DEFAULT_TIMEOUT=60 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN python -m pip install --upgrade pip setuptools wheel && \
    pip install --prefer-binary -r requirements.txt && \
    python -c "import controlflow.agents.agent as m; p=m.__file__; c=open(p).read().replace('response.json(indent=2)','response.model_dump_json(indent=2)'); open(p,'w').write(c); print('Patched CF Pydantic v2')"

# Copy worker source code
COPY src/ ./src/

# Healthcheck
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
  CMD pgrep -f "prefect worker" || exit 1

CMD ["prefect","worker","start","--pool","default-pool","--type","process"]
