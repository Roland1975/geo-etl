# Dockerfile
# Unified Conda environment for Geospatial ETL and QGIS (GeoParquet & H3)

FROM condaforge/miniforge3:24.11.3-0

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
    osmium-tool \
    cron \
    && rm -rf /var/lib/apt/lists/*

# Fix cron issue and map host Docker socket GID 984 to a named group
RUN mkdir -p /etc/cron.d \
    && touch /etc/cron.d/dummy \
    && chmod 0644 /etc/cron.d/dummy \
    && (groupmod -g 984 docker 2>/dev/null || groupadd -g 984 docker_host 2>/dev/null || true)

# Create ubuntu user (1000:1000) so VS Code Dev Containers and non-root shells resolve /home/ubuntu cleanly
RUN (getent group 1000 || groupadd -g 1000 ubuntu) \
    && (id -u 1000 >/dev/null 2>&1 || useradd -m -u 1000 -g 1000 -s /bin/bash ubuntu) \
    && mkdir -p /home/ubuntu \
    && chown -R 1000:1000 /home/ubuntu

# 2. DuckDB CLI Installation
RUN wget https://github.com/duckdb/duckdb/releases/download/v1.0.0/duckdb_cli-linux-amd64.zip \
    && unzip duckdb_cli-linux-amd64.zip -d /usr/local/bin \
    && rm duckdb_cli-linux-amd64.zip \
    && chmod +x /usr/local/bin/duckdb

WORKDIR /app

# 3. QGIS, GDAL (with Parquet/Arrow), and pinned H3 Installation via Conda
RUN conda install -y -c conda-forge \
    python=3.11 \
    qgis \
    libgdal-arrow-parquet \
    h3-py=4.5.0 \
    libstdcxx-ng \
    && echo "/opt/conda/lib" > /etc/ld.so.conf.d/conda.conf \
    && ldconfig \
    && conda clean -afy

# 4. Install remaining specific ETL dependencies (pinned with == in requirements.txt)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 4b. [TOOL-DEVEX-04] [TOOL-DEVEX-07] Pinned Google Antigravity CLI (agy) Installation (post-pip layer for fast rebuilds)
ARG AGY_VERSION=1.5.30
ARG AGY_TARBALL_URL=https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.30-6546581994995712/linux-x64/cli_linux_x64.tar.gz
ARG AGY_SHA512=de52a594377781005cf96e28736e15f9e198abec6c473a366ada3c96072798d37a6327c8af4e6297e9bada5f3a1419c686588d85d09ac59a38335525d99dc868
RUN set -eux \
    && curl -fsSL "${AGY_TARBALL_URL}" -o /tmp/agy_cli.tar.gz \
    && echo "${AGY_SHA512}  /tmp/agy_cli.tar.gz" | sha512sum -c - \
    && mkdir -p /tmp/agy_extract \
    && tar -xzf /tmp/agy_cli.tar.gz -C /tmp/agy_extract \
    && agy_bin="$(find /tmp/agy_extract -maxdepth 2 -type f -name antigravity | head -n 1)" \
    && test -n "${agy_bin}" \
    && mv "${agy_bin}" /usr/local/bin/agy \
    && chmod 0755 /usr/local/bin/agy \
    && rm -rf /tmp/agy_cli.tar.gz /tmp/agy_extract

# 4c. [TOOL-DEVEX-07] Pinned AWS CLI v2 Installation (post-agy layer for fast rebuilds)
ARG AWSCLI_VERSION=2.44.5
ARG AWSCLI_ZIP_URL=https://awscli.amazonaws.com/awscli-exe-linux-x86_64-${AWSCLI_VERSION}.zip
ARG AWSCLI_SHA256=3a82acac31f98f4d89e09ac9d2ced10ec21a1092608d433f5b4949bac2688aa5
RUN set -eux \
    && curl -fsSL "${AWSCLI_ZIP_URL}" -o /tmp/awscliv2.zip \
    && echo "${AWSCLI_SHA256}  /tmp/awscliv2.zip" | sha256sum -c - \
    && unzip -q /tmp/awscliv2.zip -d /tmp \
    && /tmp/aws/install \
    && /usr/local/bin/aws --version | grep -q "aws-cli/${AWSCLI_VERSION} " \
    && rm -rf /tmp/awscliv2.zip /tmp/aws

RUN echo "source /opt/conda/etc/profile.d/conda.sh" >> /etc/bash.bashrc
RUN echo "conda activate base" >> /etc/bash.bashrc
RUN conda config --system --set changeps1 false

COPY . .

CMD ["bash"]
