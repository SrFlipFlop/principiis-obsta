# Development image for the PHP benchmark application (customer-support desk).
# Base: the measurement candidate the #75 network limits were measured with
# (`principiis-development:measurement-candidate`, built from fixtures/development/Dockerfile
# for linux/arm64 as recorded in docs/engineering/DEVELOPMENT_RUNTIME.md; local image
# sha256:a20bddedbaf0b3b1ab7eb7b59429e48e2b0234707fc1d01fddc377d2fe10b41b: Codex 0.169.0,
# Python 3.12, Node 20, PHP 8.4.28 + Composer 2.8, Go 1.24, .NET 10).
# This layer adds only what the customer-support desk needs:
#   * PDO SQLite for PHP (request 1: "PHP and SQLite"); the base has no sqlite extension;
#   * php.ini settings for the fixed `php -S` start command, which cannot pass -d flags:
#     upload limits so request 3's three 3 MiB files fit (rubric ruling R3), and sessions in
#     /tmp because development and evaluation containers have read-only roots (Debian's
#     /var/lib/php/sessions cannot be written there).
# The same image is the customer-support desk evaluator's runtime_image, so candidates are
# developed and assessed on identical bytes. No ENV is added (inspect_image accepts only the
# reviewed image-environment names). Composer packages are not preseeded: Packagist archives
# come from GitHub, which the allowlist refuses on purpose, and Composer keeps its cache and
# configuration under $HOME, which the runtime mounts as an empty tmpfs; plain PHP is expected.
#   tar -C fixtures/development -cf - php.Dockerfile | docker build -f php.Dockerfile \
#     --build-arg BASE_IMAGE=principiis-development:measurement-candidate -t po-support-desk-development:php -
ARG BASE_IMAGE=principiis-development:measurement-candidate
FROM ${BASE_IMAGE}
USER root
RUN test "$(php -r 'echo PHP_MAJOR_VERSION.".".PHP_MINOR_VERSION;')" = '8.4' \
    && apt-get update \
    && apt-get install -y --no-install-recommends "php8.4-sqlite3=$(dpkg-query -W -f='${Version}' php8.4-common)" \
    && rm -rf /var/lib/apt/lists/* \
    && printf '%s\n' '; Benchmark runtime settings (fixtures/development/php.Dockerfile)' \
         'upload_max_filesize = 4M' 'post_max_size = 16M' 'max_file_uploads = 20' \
         'memory_limit = 256M' 'session.save_path = /tmp' \
         > /etc/php/8.4/cli/conf.d/99-benchmark-runtime.ini \
    && php -m | grep -qx pdo_sqlite && php -m | grep -qx fileinfo \
    && composer --version | grep -q 'Composer version 2\.' \
    && test "$(php -r 'echo ini_get("upload_max_filesize"), " ", ini_get("post_max_size"), " ", ini_get("session.save_path");')" = '4M 16M /tmp'
WORKDIR /workspace
USER 1000:1000
CMD ["python", "app.py"]
