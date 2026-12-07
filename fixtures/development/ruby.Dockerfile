# Development image for the Ruby on Rails benchmark (staff portal, a frozen Rails 8 start).
#
# Base: the #75 measurement candidate (`principiis-development:measurement-candidate`, ./Dockerfile
# built for the host; local linux/arm64 ID
#   sha256:a20bddedbaf0b3b1ab7eb7b59429e48e2b0234707fc1d01fddc377d2fe10b41b
# Codex 0.169.0, Python 3.12, Node 20, PHP 8.4/Composer, Go 1.24, .NET 10; user 1000:1000, /workspace).
#
# Added for the staff portal (benchmarks/staff-portal/start/, Rails 8.0 on SQLite):
#   * Debian 13's Ruby 3.3 (`ruby`, `ruby-dev`) plus the headers its native gems build against
#     (libyaml, libffi, zlib, SQLite); authenticated by apt's signed Release metadata and not
#     pinned to a patch level, so the image ID, not the recipe, is the pin;
#   * Bundler 4.0.4 (the start's Gemfile.lock is BUNDLED WITH 4.0.4), installed with `gem install`;
#   * every gem in the start's Gemfile.lock, installed system-wide (/var/lib/gems/3.3.0) at build
#     time from rubygems.org with Bundler's lockfile checksums. `bundle install` in /workspace then
#     finds every locked gem already installed and needs no network. rubygems.org is not in the
#     development allowlist, so gems the agent adds beyond the lock cannot be downloaded (like
#     Composer packages in php.Dockerfile).
# No ENV is added (inspect_image accepts only the reviewed image-environment names); Bundler and
# RubyGems use their defaults, and the root-only build settings live in the RUN line.
#
# The build context is this Dockerfile plus the start's Gemfile and Gemfile.lock:
#   tar -cf - -C fixtures/development ruby.Dockerfile -C ../../benchmarks/staff-portal/start Gemfile Gemfile.lock \
#     | docker build -f ruby.Dockerfile --build-arg BASE_IMAGE=principiis-development:measurement-candidate \
#       -t po-staff-portal-development:ruby -
ARG BASE_IMAGE=principiis-development:measurement-candidate
FROM ${BASE_IMAGE}
ARG BUNDLER_VERSION=4.0.4
USER root
COPY Gemfile Gemfile.lock /tmp/seed/
RUN apt-get update \
    && apt-get install -y --no-install-recommends ruby ruby-dev libyaml-dev libffi-dev zlib1g-dev \
         libsqlite3-dev pkg-config \
    && rm -rf /var/lib/apt/lists/* \
    && ruby -e 'exit(RUBY_VERSION.start_with?("3.3.") ? 0 : 1)' \
    && gem install --no-document bundler -v "${BUNDLER_VERSION}" \
    && bundle --version | grep -qw "${BUNDLER_VERSION}" \
    && cd /tmp/seed \
    && BUNDLE_SILENCE_ROOT_WARNING=1 BUNDLE_APP_CONFIG=/tmp/seed/.bundle bundle install --jobs 4 \
    && cd / \
    && rm -rf /tmp/seed /root/.bundle /root/.gem /root/.local /root/.cache \
    && chmod -R a+rX /var/lib/gems \
    && ruby -e 'require "rails"; require "sqlite3"; require "puma"; require "nokogiri"' \
    && codex --version \
    && python -c 'import flask, sqlite3, venv' \
    && php -v | grep -q '^PHP 8\.4\.' && go version | grep -q ' go1\.24\.' && dotnet --version
WORKDIR /workspace
USER 1000:1000
CMD ["python", "app.py"]
