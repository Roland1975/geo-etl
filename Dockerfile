# Dockerfile
# [GLOBAL-ARC-1] Dockerized environment for the Python ETL and DuckDB

# Use a Python 3.11 "slim" image for a good balance between lightness and compatibility
FROM python:3.11-slim

# Prevent Python from writing .pyc files to disk
ENV PYTHONDONTWRITEBYTECODE=1
# Force direct display of logs in the console
ENV PYTHONUNBUFFERED=1

# Install C/C++ libraries required for compilation, spatial processing, and DuckDB CLI extraction
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgeos-dev \
    proj-bin \
    curl \
    wget \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Download and install DuckDB CLI (Linux AMD64) globally in the $PATH
RUN wget https://github.com/duckdb/duckdb/releases/download/v1.0.0/duckdb_cli-linux-amd64.zip \
    && unzip duckdb_cli-linux-amd64.zip -d /usr/local/bin \
    && rm duckdb_cli-linux-amd64.zip \
    && chmod +x /usr/local/bin/duckdb

# Define the working directory in the container
WORKDIR /app

# Copy the dependencies file and install
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy the rest of the source code
COPY . .

# Expose port 8000 to serve HTML files (Kepler.gl)
EXPOSE 8000

# By default, launch a Bash shell
CMD ["bash"]