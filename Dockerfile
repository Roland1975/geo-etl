# Dockerfile
# Environnement unifié pour l'ETL (DuckDB/CLI) et le Viewer (Streamlit/GDAL)

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Variables d'environnement pour compiler GDAL/GeoPandas
ENV CPLUS_INCLUDE_PATH=/usr/include/gdal
ENV C_INCLUDE_PATH=/usr/include/gdal

# Installation des dépendances système (C++, Spatial, DuckDB CLI, GDAL)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgeos-dev \
    proj-bin \
    gdal-bin \
    libgdal-dev \
    gcc \
    curl \
    wget \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Téléchargement et installation de DuckDB CLI
RUN wget https://github.com/duckdb/duckdb/releases/download/v1.0.0/duckdb_cli-linux-amd64.zip \
    && unzip duckdb_cli-linux-amd64.zip -d /usr/local/bin \
    && rm duckdb_cli-linux-amd64.zip \
    && chmod +x /usr/local/bin/duckdb

WORKDIR /app

# Copie et installation des dépendances Python unifiées
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY . .

# Ports : 8000 pour tests web locaux (Kepler) / 8501 pour Streamlit
EXPOSE 8000 8501

CMD ["bash"]