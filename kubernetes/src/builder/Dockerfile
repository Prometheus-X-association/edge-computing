FROM python:3.15-alpine
LABEL maintainer="czentye@tmit.bme.hu"
WORKDIR /usr/src/builder
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apk add --no-cache --repository=https://dl-cdn.alpinelinux.org/alpine/edge/community skopeo~=1.25.2
COPY requirements.txt .
RUN python3 -m pip install --no-cache-dir -U -r requirements.txt
COPY ./app ./app
EXPOSE 9999
RUN echo "python3 -m app -v" > /usr/bin/run-builder && chmod +x /usr/bin/run-builder
CMD ["python3", "-m", "app"]