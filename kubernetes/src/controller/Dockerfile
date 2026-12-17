FROM python:3.15-alpine
LABEL maintainer="czentye@tmit.bme.hu"
ARG WORKER_NS="ptx-edge"
WORKDIR /usr/src/controller
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
ENV WORKER_NS=${WORKER_NS}
COPY requirements.txt .
RUN python3 -m pip install --no-cache-dir -U -r requirements.txt
COPY ./app ./app
EXPOSE 8080
RUN echo "kopf run --verbose --standalone --dev -n ${NS} app/controller.py" > /usr/bin/run-controller && \
                                                                                    chmod a+x /usr/bin/run-controller
CMD [ "kopf", "run", "--liveness=http://0.0.0.0:8080/healthz", "--standalone", "--namespace=${WORKER_NS}", \
                     "app/controller.py"]