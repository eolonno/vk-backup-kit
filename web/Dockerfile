# The web app: a Bun server plus rclone. See docs/web.md. Build context: this folder.

FROM oven/bun:1.5.0 AS build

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

WORKDIR /app
COPY package.json bun.lock bunfig.toml ./
RUN bun install --frozen-lockfile
COPY . .
RUN bun run build \
    && rm -rf node_modules \
    && bun install --frozen-lockfile --production

FROM oven/bun:1.5.0-slim

LABEL org.opencontainers.image.source="https://github.com/eolonno/vk-backup-kit" \
    org.opencontainers.image.licenses="MIT"

COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=build /usr/local/bin/rclone /usr/local/bin/rclone
WORKDIR /app
COPY --from=build /app/package.json ./
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/build ./build
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/entrypoint

# The folders are writable for every user, because compose may run the container as your own.
RUN mkdir -p /data /cache /backup && chmod 1777 /data /cache

ENV NODE_ENV=production \
    HOME=/tmp \
    HOST=0.0.0.0 \
    PORT=8080 \
    BODY_SIZE_LIMIT=Infinity \
    VKBACKUP_CATALOG=/data/catalog.sqlite \
    VKBACKUP_LOCAL_ROOT=/backup \
    VKBACKUP_CACHE_DIR=/cache/web

USER 10001
VOLUME ["/cache"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD ["bun", "-e", "const r = await fetch(`http://127.0.0.1:${process.env.PORT}/healthz`); process.exit(r.ok ? 0 : 1)"]

ENTRYPOINT ["entrypoint"]
CMD ["bun", "build/index.js"]
