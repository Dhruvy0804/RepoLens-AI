ARG PYTHON_IMAGE=python:3.11-slim
FROM ${PYTHON_IMAGE}
ARG REQUIREMENTS_FILE=requirements.txt
COPY ${REQUIREMENTS_FILE} /tmp/project-requirements.txt
RUN pip install --no-cache-dir -r /tmp/project-requirements.txt
WORKDIR /repo
