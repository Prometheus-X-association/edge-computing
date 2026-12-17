FROM python:3.15-alpine
LABEL maintainer="czentye@tmit.bme.hu"
WORKDIR /usr/src/api
ARG ROOT_PATH="/ptx-edge/api/v1"
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
ENV API_ROOT_PATH="${ROOT_PATH}"
COPY requirements.txt pyproject.toml ./
RUN python3 -m pip install --no-cache-dir -U -r requirements.txt
COPY ./app ./app
EXPOSE 8080
RUN echo "uvicorn app.main:app --host=0.0.0.0 --port=8080 --reload --reload-dir=app \
            --proxy-headers --forwarded-allow-ips='*' --root-path=${ROOT_PATH} \
            --access-log --log-level=debug" >/usr/bin/run-api && chmod +x /usr/bin/run-api
CMD ["uvicorn", "app.main:app", "--host=0.0.0.0", "--port=8080", "--workers=2", "--root-path=${ROOT_PATH}", \
            "--proxy-headers", "--forwarded-allow-ips='*'", "--access-log", "--log-level=info" ]
