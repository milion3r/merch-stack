FROM python:3.11-slim

LABEL description="Secure PyInvoke API for AI Stack"
LABEL version="1.3.0"
LABEL maintainer="AI Stack Team"

WORKDIR /app

# Install system dependencies including Docker CLI
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        curl \
        ca-certificates \
        gnupg \
        lsb-release && \
    # Install Docker CLI
    install -m 0755 -d /etc/apt/keyrings && \
    curl -fsSL https://download.docker.com/linux/debian/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg && \
    chmod a+r /etc/apt/keyrings/docker.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian $(lsb_release -cs) stable" > /etc/apt/sources.list.d/docker.list && \
    apt-get update && \
    apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Create non-root user and add to docker group
RUN groupadd -g 999 docker || true && \
    useradd -m -s /bin/bash -G docker apiuser

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY invoke_api.py .
COPY tasks.py .
RUN chown -R apiuser:apiuser /app

# Switch to non-root user
USER apiuser

# Environment
ENV FLASK_ENV=production \
    INVOKE_API_PORT=5000 \
    PYTHONUNBUFFERED=1

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
  CMD curl -f http://localhost:5000/health || exit 1

EXPOSE 5000
CMD ["python", "invoke_api.py"]
