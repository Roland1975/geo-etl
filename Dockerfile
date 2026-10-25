# Dockerfile
# VERSION ID: DKF36
# Unified Conda environment for Geospatial ETL and QGIS (GeoParquet & H3)

FROM condaforge/miniforge3:latest

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PATH="/home/ubuntu/.local/bin:${PATH}"

# 1. System dependencies and Graphics Drivers (Mesa/GLX) + Docker CLI (DooD) + SSH & Cron
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    curl \
    wget \
    unzip \
    libgl1 \
    libglx-mesa0 \
    libgl1-mesa-dri \
    libx11-xcb1 \
    docker.io \
    docker-compose-v2 \
    openssh-client \
    cron \
    && rm -rf /var/lib/apt/lists/*

# Fix cron issue and map host Docker socket GID 984 to a named group
RUN mkdir -p /etc/cron.d \
    && touch /etc/cron.d/dummy \
    && chmod 0644 /etc/cron.d/dummy \
    && (groupmod -g 984 docker 2>/dev/null || groupadd -g 984 docker_host 2>/dev/null || true)

# 2. DuckDB CLI Installation
RUN wget https://github.com/duckdb/duckdb/releases/download/v1.0.0/duckdb_cli-linux-amd64.zip \
    && unzip duckdb_cli-linux-amd64.zip -d /usr/local/bin \
    && rm duckdb_cli-linux-amd64.zip \
    && chmod +x /usr/local/bin/duckdb

# 2b. [TOOL-DEVEX-04] Official Google Antigravity CLI (agy) Installation for Headless Nightly Audits
RUN curl -fsSL https://antigravity.google/cli/install.sh | bash \
    && cp /root/.local/bin/agy /usr/local/bin/agy \
    && chmod 0755 /usr/local/bin/agy

WORKDIR /app

# 3. QGIS, GDAL (with Parquet/Arrow), and pinned H3 Installation via Conda
RUN mamba update -n base -c conda-forge conda mamba -y && \
    conda install -y -c conda-forge \
    python=3.11 \
    qgis \
    libgdal-arrow-parquet \
    h3-py=4.5.0 \
    && conda clean -afy

# 4. Install remaining specific ETL dependencies (pinned with == in requirements.txt)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN echo "source /opt/conda/etc/profile.d/conda.sh" >> /etc/bash.bashrc
RUN echo "conda activate base" >> /etc/bash.bashrc

COPY . .

CMD ["bash"]