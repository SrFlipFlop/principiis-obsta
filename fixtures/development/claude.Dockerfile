# Claude Code as the developer (#158): one layer on top of an application's existing development
# image, so the toolchain, start dependencies and user are exactly the ones the Codex developer had.
#
#   docker tag <the app's runtime.json image, sha256:...> principiis-base:<app>
#   docker build -f fixtures/development/claude.Dockerfile \
#     --build-arg BASE_IMAGE=principiis-base:<app> -t principiis-claude:<app> fixtures/development
#
# (BuildKit cannot take a bare image ID in FROM, hence the local tag.)
#
# Put the resulting image ID in runtime.json's `developer` block. The judge (functionality evaluator
# and security review) keeps the top-level Codex image. No ENV is added (inspect_image accepts only
# the reviewed image-environment names); Claude Code's settings are passed per session instead
# (development_runtime.CLAUDE_ENVIRONMENT), updates included.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG CLAUDE_CODE_VERSION=2.1.358
USER root
# socat: Claude Code's Linux command sandbox (with the image's bubblewrap) needs it.
RUN apt-get update && apt-get install -y --no-install-recommends socat && rm -rf /var/lib/apt/lists/*
RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && npm cache clean --force \
    && claude --version | grep -q "^${CLAUDE_CODE_VERSION} (Claude Code)"
USER 1000:1000
