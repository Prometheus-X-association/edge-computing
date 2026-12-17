FROM python:3.15-alpine
LABEL maintainer="czentye@tmit.bme.hu"
WORKDIR /usr/src/scheduler
ARG WORKER_NS="ptx-edge"
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
ENV WORKER_NS=${WORKER_NS}
COPY requirements.txt .
RUN python3 -m pip install --no-cache-dir -U -r requirements.txt
COPY ./app ./app
RUN echo "kopf run --verbose --standalone --dev -n ${WORKER_NS} app/scheduler.py" > /usr/bin/run-scheduler && \
                                                                                    chmod a+x /usr/bin/run-scheduler
CMD [ "kopf", "run", "--liveness=http://0.0.0.0:8080/healthz", "--standalone", "--namespace=${WORKER_NS}", \
                     "app/scheduler.py"]