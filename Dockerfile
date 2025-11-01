# Multi-stage Dockerfile for EDDN using Python 3.13
FROM python:3.13-slim-bookworm AS base

# Set environment variables
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    libffi-dev \
    libssl-dev \
    libzmq3-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN groupadd --gid 1000 eddn \
    && useradd --uid 1000 --gid eddn --shell /bin/bash --create-home eddn

WORKDIR /app

# Copy requirements and install dependencies
COPY requirements-python313.txt .
RUN pip install --no-cache-dir -r requirements-python313.txt

# Development stage
FROM base AS development

# Install development dependencies
RUN pip install --no-cache-dir \
    black \
    ruff \
    mypy \
    pytest \
    pytest-asyncio \
    pytest-cov \
    bandit \
    safety

# Copy source code
COPY . .

# Change ownership to non-root user
RUN chown -R eddn:eddn /app

USER eddn

# Production stage
FROM base AS production

# Copy only necessary files
COPY src/ ./src/
COPY schemas/ ./schemas/
COPY pyproject.toml .

# Change ownership to non-root user
RUN chown -R eddn:eddn /app

USER eddn

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8081/health/')" || exit 1

# Default command
CMD ["python", "-m", "uvicorn", "src.eddn.modern_gateway:app", "--host", "0.0.0.0", "--port", "8081"]