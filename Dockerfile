# vkbackup with rclone, FFmpeg and yt-dlp: the worker, all commands, and the small viewer.
# See docs/docker.md.

FROM python:3.15-slim AS build

# Set by BuildKit. A default here would override it.
ARG TARGETARCH
ARG RCLONE_VERSION=1.76.1
ARG RCLONE_SHA256_AMD64=76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31
ARG RCLONE_SHA256_ARM64=3eef4b7ed3f71f9d8c37ab63939caafb35f61441819bb91c53b4ce5c1181c698

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*

RUN set -eu; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in \
        amd64) sum="$RCLONE_SHA256_AMD64" ;; \
        arm64) sum="$RCLONE_SHA256_ARM64" ;; \
        *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac; \
    name="rclone-v${RCLONE_VERSION}-linux-${arch}"; \
    curl -fsSL -o /tmp/rclone.zip "https://downloads.rclone.org/v${RCLONE_VERSION}/${name}.zip"; \
    echo "${sum}  /tmp/rclone.zip" | sha256sum -c -; \
    unzip -q /tmp/rclone.zip -d /tmp; \
    install -m 0755 "/tmp/${name}/rclone" /usr/local/bin/rclone

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN python -m venv /opt/vkbackup && /opt/vkbackup/bin/pip install --no-cache-dir '.[video]'

FROM python:3.15-slim

LABEL org.opencontainers.image.source="https://github.com/eolonno/vk-backup-kit" \
    org.opencontainers.image.licenses="MIT"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /usr/local/bin/rclone /usr/local/bin/rclone
COPY --from=build /opt/vkbackup /opt/vkbackup
COPY deploy/container.toml /etc/vkbackup/vkbackup.toml
COPY deploy/container.toml /usr/local/share/vkbackup/container.toml
COPY --chmod=0755 deploy/entrypoint.sh /usr/local/bin/entrypoint
COPY --chmod=0755 deploy/worker-health.sh /usr/local/bin/worker-health

# The folders are writable for every user, because compose may run the container as your own.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin vkbackup \
    && mkdir -p /data /published /cache /backup /import \
    && chmod 1777 /data /published /cache

ENV PATH="/opt/vkbackup/bin:$PATH" \
    HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VKBACKUP_CONFIG=/etc/vkbackup/vkbackup.toml \
    VKBACKUP_STORAGE_PATH=/backup

USER 10001
VOLUME ["/cache"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('VKBACKUP_VIEWER_PORT', '8080') + '/healthz', timeout=8)"]

ENTRYPOINT ["entrypoint"]
CMD ["serve"]
