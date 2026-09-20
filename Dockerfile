# Dockerfile
# VERSION ID: DKF31
# Unified Conda environment for Geospatial ETL and QGIS (GeoParquet & H3)
FROM condaforge/miniforge3:latest

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# 1. System dependencies and Graphics Drivers (Mesa/GLX)
# These are required for QGIS hardware acceleration (UI) and basic compilation.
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
    && rm -rf /var/lib/apt/lists/*

# 2. DuckDB CLI Installation
RUN wget https://github.com/duckdb/duckdb/releases/download/v1.0.0/duckdb_cli-linux-amd64.zip \
    && unzip duckdb_cli-linux-amd64.zip -d /usr/local/bin \
    && rm duckdb_cli-linux-amd64.zip \
    && chmod +x /usr/local/bin/duckdb

WORKDIR /app

# 3. QGIS, GDAL (with Parquet/Arrow), and H3 Installation via Conda
#
# WHY CONDA IS STRICTLY REQUIRED HERE:
# Standard Linux APT repositories (Debian/Ubuntu) provide outdated versions of QGIS and GDAL.
# More importantly, standard APT packages DO NOT compile GDAL with Apache Arrow support
# because of the heavy and complex C++ dependency tree required by Arrow. Without this,
# QGIS cannot read or write GeoParquet files.
# Conda-forge effortlessly resolves these deep C++ dependencies and provides pre-compiled,
# up-to-date binaries where QGIS, GDAL, and Apache Arrow are properly linked together.
#
# (Note: We update base tools and use 'conda install' instead of 'mamba install' below
# to bypass a known libmamba archive extraction cache bug within Docker's OverlayFS).
RUN mamba update -n base -c conda-forge conda mamba -y && \
    conda install -y -c conda-forge \
    python=3.11 \
    qgis \
    libgdal-arrow-parquet \
    h3-py \
    && conda clean -afy

# 4. Install remaining specific ETL dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["bash"]