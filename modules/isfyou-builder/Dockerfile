# Dockerfile
# Lightweight Python 3.11 container for isfyou-builder (static Jinja2 studio + pinned AGY CLI)

FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PATH="/home/ubuntu/.local/bin:${PATH}"

# 1. Minimal system dependencies (SSH client, rsync for one-way site publishing, Make)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    make \
    openssh-client \
    rsync \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# 2. Non-root ubuntu user (1000:1000) matching tuxedo2 UID/GID
RUN (getent group 1000 || groupadd -g 1000 ubuntu) \
    && (id -u 1000 >/dev/null 2>&1 || useradd -m -u 1000 -g 1000 -s /bin/bash ubuntu) \
    && mkdir -p /home/ubuntu \
    && chown -R 1000:1000 /home/ubuntu

WORKDIR /app

# 3. Strictly pinned Python dependencies (100% == aligned with workspace runtime)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 4. Pinned Google Antigravity CLI (agy) installation with SHA-512 verification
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

COPY . .

CMD ["bash"]
