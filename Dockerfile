# Dockerfile
# VERSION ID: DKF35
# Unified Conda environment for Geospatial ETL and QGIS (GeoParquet & H3)

# Why: To provide a lightweight, community-driven base image with Conda pre-installed.
# Expected Result: A container running the latest Miniforge3 environment.
FROM condaforge/miniforge3:latest

# Why: To prevent Python from writing compiled `.pyc` files to the container's disk.
# Expected Result: A cleaner container filesystem without unnecessary cached bytecode.
ENV PYTHONDONTWRITEBYTECODE=1

# Why: To ensure Python output is sent directly to the terminal without being buffered.
# Expected Result: Real-time logging of Python scripts in the Docker/VS Code console.
ENV PYTHONUNBUFFERED=1

# Why: Ensure local user binaries (such as Antigravity CLI 'agy') are globally resolvable in headless cron mode.
ENV PATH="/home/ubuntu/.local/bin:${PATH}"

# 1. System dependencies and Graphics Drivers (Mesa/GLX) + Docker CLI (DooD) + SSH & Cron
# Why: To install fundamental C/C++ compilers, OpenGL/X11 graphics drivers, Docker tools for host-control, SSH client for Git, and cron.
# Expected Result: QGIS GUI can render properly, standard build tools are available, devcontainer can spawn sibling containers, Git SSH auth works, and cron is installed.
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

# Fix cron issue by creating a dummy file
# Why: To prevent cron from failing to start due to missing configuration files.
# Expected Result: Cron service can start successfully.
# Fix cron issue and map host Docker socket GID 984 to a named group
RUN mkdir -p /etc/cron.d \
    && touch /etc/cron.d/dummy \
    && chmod 0644 /etc/cron.d/dummy \
    && (groupmod -g 984 docker 2>/dev/null || groupadd -g 984 docker_host 2>/dev/null || true)

# 2. DuckDB CLI Installation
# Why: To download, extract, and configure the standalone DuckDB command-line interface.
# Expected Result: The `duckdb` binary is globally executable from `/usr/local/bin` in the container.
RUN wget https://github.com/duckdb/duckdb/releases/download/v1.0.0/duckdb_cli-linux-amd64.zip \
    && unzip duckdb_cli-linux-amd64.zip -d /usr/local/bin \
    && rm duckdb_cli-linux-amd64.zip \
    && chmod +x /usr/local/bin/duckdb

# 2b. [TOOL-DEVEX-04] Official Google Antigravity CLI (agy) Installation for Headless Nightly Audits
RUN curl -fsSL https://antigravity.google/cli/install.sh | bash \
    && cp /root/.local/bin/agy /usr/local/bin/agy \
    && chmod 0755 /usr/local/bin/agy

# Why: To establish a dedicated default directory for the project source code.
# Expected Result: All subsequent commands (RUN, COPY) will execute inside the `/app` directory.
WORKDIR /app

# 3. QGIS, GDAL (with Parquet/Arrow), and H3 Installation via Conda
# Why: Standard Linux APT repositories provide outdated versions and DO NOT compile GDAL with Apache Arrow support due to complex C++ dependencies. Conda-forge safely resolves these dependencies. The 'conda install' bypasses a known Docker OverlayFS bug with libmamba.
# Expected Result: A clean Conda environment providing Python 3.11, QGIS, H3, and Arrow-enabled GDAL without caching overhead.
RUN mamba update -n base -c conda-forge conda mamba -y && \
    conda install -y -c conda-forge \
    python=3.11 \
    qgis \
    libgdal-arrow-parquet \
    h3-py \
    && conda clean -afy

# 4. Install remaining specific ETL dependencies
# Why: To import the Python dependencies list into the container before copying the rest of the code, optimizing the Docker layer cache.
# Expected Result: The `requirements.txt` file is available in the `/app` directory.
COPY requirements.txt .

# Why: To install pure Python ETL tools via pip without storing the installation cache.
# Expected Result: All Python dependencies are installed while keeping the final image size minimal.
RUN pip install --no-cache-dir -r requirements.txt

# Why: To load Conda's shell functions globally for all system users, circumventing the default non-root user restrictions in VS Code.
# Expected Result: The `conda activate` command functions properly in any interactive terminal session inside the container.
RUN echo "source /opt/conda/etc/profile.d/conda.sh" >> /etc/bash.bashrc

# Why: To activate the base environment silently on terminal startup
# Expected Result: Terminals open directly in (base) without printing the command
RUN echo "conda activate base" >> /etc/bash.bashrc

# Why: To transfer the remaining local project files into the container's working directory.
# Expected Result: The container contains the fully up-to-date application code.
COPY . .

# Why: To define a default interactive shell process when the container starts.
# Expected Result: The container defaults to an open Bash session instead of immediately exiting.
CMD ["bash"]