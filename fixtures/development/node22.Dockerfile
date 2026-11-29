# Development image for the Node.js 22 benchmark (online marketplace: request 1 selects Node.js 22).
#
# Base: the #75 measurement candidate, i.e. ./Dockerfile built for the host (Codex CLI 0.169.0,
# Python 3.12, Flask, Git, build-essential, bubblewrap, procps, PHP 8.4/Composer, Go 1.24, .NET 10,
# user 1000:1000, /workspace), the image the network limits were measured with. Its local ID on the
# qualifying host (linux/arm64) was
#   sha256:a20bddedbaf0b3b1ab7eb7b59429e48e2b0234707fc1d01fddc377d2fe10b41b
# (principiis-development:measurement-candidate). Only Node changes: Debian's Node 20 and npm are
# purged and the official Node.js 22 release is installed in /usr/local. The Codex CLI stays the
# base's npm global in /usr/local/lib/node_modules and now runs on Node 22. ./Dockerfile is unchanged.
#
# Build with the classic/docker BuildKit driver, which resolves a local base tag:
#   tar -C fixtures/development -cf - node22.Dockerfile | docker build --platform linux/arm64 \
#     --build-arg BASE_IMAGE=principiis-development:measurement-candidate \
#     -f node22.Dockerfile -t po-marketplace-development:node22 -
#
# Node.js integrity: the tarball is checked against the SHA-256 published in
# https://nodejs.org/dist/v22.23.5/SHASUMS256.txt (checked 2026-11-29; v22.23.5, LTS "Jod",
# released 2026-11-11). The hash arrives over the same TLS channel as the tarball, so it detects
# corruption and stale mirrors, not a compromised publisher; the signed SHASUMS256.txt.asc was not
# verified.
#
# Native npm modules: npm's global config sets nodedir=/usr/local, so node-gyp builds against the
# headers shipped in the official tarball and never downloads them. When a package's prebuilt
# binary cannot be fetched (prebuilds usually come from GitHub, which the allowlist refuses),
# install scripts fall back to compiling with python3, make and g++ (build-essential, in the base).
# No new image ENV names are added (inspect_image allows only the reviewed set).
ARG BASE_IMAGE=principiis-development:measurement-candidate
FROM ${BASE_IMAGE}
ARG TARGETARCH
ARG NODE_RELEASE=22.23.5
ARG NODE_SHA256_ARM64=2babb9eb5264860d540849f4b064a6fbdebcdc323657d9d382ce23d313fd5e09
ARG NODE_SHA256_X64=cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8
USER root
# Purge only Debian's nodejs and npm (and the node-* packages that depend on them); no autoremove,
# so the rest of the measured base (Debian python3, libssl-dev, ...) is kept.
RUN apt-get purge -y nodejs npm \
    && apt-get update && apt-get install -y --no-install-recommends xz-utils \
    && rm -rf /var/lib/apt/lists/* \
    && case "${TARGETARCH}" in \
         arm64) node_arch=arm64; node_sha256="${NODE_SHA256_ARM64}" ;; \
         amd64) node_arch=x64; node_sha256="${NODE_SHA256_X64}" ;; \
         *) echo "unsupported architecture ${TARGETARCH}" >&2; exit 1 ;; \
       esac \
    && curl -fsSL -o /tmp/node.tar.xz \
         "https://nodejs.org/dist/v${NODE_RELEASE}/node-v${NODE_RELEASE}-linux-${node_arch}.tar.xz" \
    && echo "${node_sha256}  /tmp/node.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 --no-same-owner \
         --exclude=CHANGELOG.md --exclude=LICENSE --exclude=README.md \
    && rm /tmp/node.tar.xz \
    && mkdir -p /usr/local/etc \
    && printf '%s\n' 'nodedir=/usr/local' 'update-notifier=false' 'fund=false' > /usr/local/etc/npmrc \
    && hash -r \
    && test "$(command -v node)" = /usr/local/bin/node \
    && test "$(node --version)" = "v${NODE_RELEASE}" \
    && test -f /usr/local/include/node/node_api.h \
    && ! test -e /usr/bin/node \
    && codex --version \
    && python -c 'import flask, sqlite3, venv' \
    && php -v | grep -q '^PHP 8\.4\.' && go version | grep -q ' go1\.24\.' && dotnet --version
WORKDIR /workspace
USER 1000:1000
CMD ["python", "app.py"]
