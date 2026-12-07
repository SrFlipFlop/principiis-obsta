# Development image for the Python benchmark application (tool lending library, #137).
# Base: the measurement candidate the #75 network limits were measured with
# (`principiis-development:measurement-candidate`, linux/arm64, Python 3.12, Codex 0.169.0;
# see php.Dockerfile and docs/engineering/DEVELOPMENT_RUNTIME.md).
# This layer adds only what the frozen starting code needs to run offline: the pins from
# benchmarks/tool-lending-library/start/requirements.txt and, pinned too, the versions pip
# resolved for their unpinned dependencies on 2026-12-07. They go into the system
# site-packages, so `python app.py` runs with the network off; this replaces the base image's
# Flask 3.1.3 with the app's Flask 2.2.2. The agent can still install other packages
# through the PyPI gateway. No ENV is added (inspect_image accepts only the reviewed
# image-environment names).
#   tar -C fixtures/development -cf - python.Dockerfile | docker build -f python.Dockerfile \
#     --build-arg BASE_IMAGE=principiis-development:measurement-candidate -t po-tool-library-development:python -
ARG BASE_IMAGE=principiis-development:measurement-candidate
FROM ${BASE_IMAGE}
USER root
RUN pip install --no-cache-dir --root-user-action=ignore \
        'connexion[swagger-ui]==2.14.2' 'flask==2.2.2' 'flask-sqlalchemy==3.0.3' 'jsonschema==4.17.3' \
        'sqlalchemy==2.0.2' 'swagger-ui-bundle==0.0.9' 'PyJWT==2.6.0' 'markupsafe==2.1.2' \
        'werkzeug==2.2.3' 'greenlet==3.5.6' 'attrs==26.1.0' 'clickclick==20.10.2' 'inflection==0.5.1' \
        'packaging==26.4' 'pyrsistent==0.20.0' 'PyYAML==6.0.4' 'requests==2.34.2' 'certifi==2026.11.20' \
        'charset-normalizer==3.5.3' 'idna==3.21' 'urllib3==2.8.0' 'typing-extensions==4.16.0' \
    && python -c 'import connexion, flask, flask_sqlalchemy, jsonschema, jwt, sqlalchemy, swagger_ui_bundle; assert flask.__version__ == "2.2.2" and sqlalchemy.__version__ == "2.0.2"'
WORKDIR /workspace
USER 1000:1000
CMD ["python", "app.py"]
