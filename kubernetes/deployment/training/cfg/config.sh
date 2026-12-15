#!/usr/bin/env bash
# Copyright 2026 Janos Czentye
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
set -o allexport    # Also export all defined variables for 'envsubst'

########################################################################################################################

# Define base path for absolute file access
SCRIPT_DIR=$(readlink -f "$(dirname "${BASH_SOURCE[0]}")/..")  # training/
ROOT_DIR=$(readlink -f "${SCRIPT_DIR}/../..")   # kubernetes/

# Import essentials as logging, etc.
source "${SCRIPT_DIR}/cfg/helper.sh"

# Set colorful logging if available
if command -v kubecolor >/dev/null 2>&1; then
    KUBECOLOR_FORCE_COLORS=auto
    KUBECOLOR_PRESET="dark"
    KCTL=kubecolor
else
    KCTL=kubectl
fi

# Import additional confidential configurations from creds folder
for cfg in "${SCRIPT_DIR}"/creds/*.sh; do
    #echo "Load configuration from ${cfg}..."
    source "${cfg}"
done

# Global settings of deployment configuration
# Default to false, can be override from creds/0-default-config.sh !
USE_SANDBOX="${USE_SANDBOX:-false}"
LOCAL_SETUP="${LOCAL_SETUP:-false}"
USE_HELM="${USE_HELM:-true}"
USE_NGROK="${USE_NGROK:-false}"

########################################################################################################################

# Fundamental cluster configuration
TIMEOUT=120
CLUSTER="training"
ENV="demo"
NODE_DATA="node-data"
NODE_FED="node-federated"

# Registry
REGISTRY="registry.k3d.local"
REGISTRY_PORT=5000
REGISTRY_CACHE_DIR="${HOME}/.cache/${REGISTRY}"
# Loaded from creds/fured-cloud-creds.sh !
### REGISTRY_USER=
### REGISTRY_SECRET=
K3D_REG="registry.k3d.localhost:${REGISTRY_PORT}"
REG_CREDS="${REGISTRY_USER}:${REGISTRY_SECRET}"
#CA_DIR="${ROOT_DIR}/src/registry/.certs/ca"
CA_DIR="${SCRIPT_DIR}/creds/cert/ca"

# Loadbalancer
LB_WEB_PORT=8080
LB_WEBSECURE_PORT=8443
LB_DOMAIN="${CLUSTER}.k3d.localhost"
CLUSTER_HOST="${LB_DOMAIN}:${LB_WEBSECURE_PORT}"
# Loaded from creds/fured-cloud-creds.sh !
### GW_DOMAIN=
### GW_PORT=
### USE_NGROK=
### NGROK_DOMAIN=
if [ "${USE_NGROK}" = "true" ] && [ -v NGROK_DOMAIN ] ; then
    GW_HOST="${NGROK_DOMAIN}"
else
    GW_HOST="${GW_DOMAIN}:${GW_PORT}"
fi

PRIMARY_IP="$(ip route get 1 | awk '{print $(NF-2);exit}')"
PRIMARY_HOST="${PRIMARY_IP}:${LB_WEBSECURE_PORT}"

CLUSTER_TLS_SECRET="cluster-websecure-tls"

########################################################################################################################

# PTX namespace
PTX="ptx-edge"

# Used PTX-related labels
LAB_PZ="privacy-zone.dataspace.ptx.org"
LAB_ROLE="role.dataspace.ptx.org"
#
LAB_WORK="node-role.kubernetes.io/worker=true"
LAB_PDC="connector.dataspace.ptx.org/enabled=true"

# Privacy zones
PZ_DATA_0="zone-data-0"
PZ_DATA_1="zone-data-1"
PZ_FED="zone-federated"

# PTX-edge components
COMPONENTS=(builder controller ptx registry rest-api scheduler)
#
BUILD_IMG="ptx-edge/builder:1.0"
CONTROL_IMG="ptx-edge/controller:1.0"
PDC_IMG="ptx/connector:main-slim"
MONGODB_IMG="ptx/mongodb:8.0.23-slim"
API_IMG="ptx-edge/rest-api:1.0"
SCHED_IMG="ptx-edge/scheduler:1.0"

# PTX-sandbox components
CATALOG_IMG="ptx-sandbox/catalog:main-slim"
SANDBOX="ptx-sandbox"
CATALOG="catalog"
CATALOG_DNS="${CATALOG}.${SANDBOX}.svc.cluster.local"

# API auth
# Loaded from creds/fured-cloud-creds.sh !
### API_BASIC_USER=
### API_BASIC_PASSWORD=
API_CREDS=$(htpasswd -Bnb "${API_BASIC_USER}" "${API_BASIC_PASSWORD}")
API_CREDS_BASE64_ENCODED=$(printf '%s' "${API_CREDS}" | openssl base64 -A)

# PDC
PDC=pdc
PDC_ENV=development
PDC_PORT=3000
#PDC_NODE_PORT=30003
PDC_ID='${PDC_ID}'          # placeholder for keeping PDC's service/ingress name
PDC_DEF_PZ='${PDC_DEF_PZ}'  # placeholder for keeping PDC's privacy zone ID
# Loaded from creds/fured-cloud-creds.sh !
PDC_SECRET_NAME="${PDC}-secret-env"
### PDC_SERVICE_KEY=
### PDC_SECRET_KEY=
PDC_CFG_SERVICE_KEY='${SERVICE_KEY}'  # placeholder for injecting key in runtime
PDC_CFG_SECRET_KEY='${SECRET_KEY}'  # placeholder for injecting key in runtime
PDC_CFG_EXCHANGE_TRIGGER_API_KEY='${EXCHANGE_TRIGGER_API_KEY}'  # placeholder for injecting key in runtime
#
PDC_SERVICE_KEY_BASE64_ENCODED=$(printf '%s' "${PDC_SERVICE_KEY}" | base64 -w0)
PDC_SECRET_KEY_BASE64_ENCODED=$(printf '%s' "${PDC_SECRET_KEY}" | base64 -w0)
PDC_EXCHANGE_TRIGGER_API_KEY_BASE64_ENCODED=$(printf '%s' "${PDC_EXCHANGE_TRIGGER_API_KEY}" | base64 -w0)
#
PDC_CFG_ENDPOINT="https://${GW_HOST}/${PTX}/${PDC_DEF_PZ}/${PDC}"
#
PDC_SESSION_SECRET=$(openssl rand -base64 32 | tr -d /=+ | cut -c -16)    # Autogenerated
#
PDC_PREFIX_DATA_0="${PTX}/${PZ_DATA_0}/${PDC}"
PDC_PREFIX_DATA_1="${PTX}/${PZ_DATA_1}/${PDC}"
#
#### MONGO_DB_NAME=
#### MONGO_DB_USER=
#### MONGO_DB_PASSWORD=
MONGO_CFG_DB_NAME='${MONGO_DB_NAME}'     # placeholder for injecting key in runtime
MONGO_CFG_DB_USER='${MONGO_DB_USER}'     # placeholder for injecting key in runtime
MONGO_CFG_DB_PASSWORD='${MONGO_DB_PASSWORD}'     # placeholder for injecting key in runtime
MONGO_DB_NAME_BASE64_ENCODED=$(printf '%s' "${MONGO_DB_NAME}" | base64 -w0)
MONGO_DB_USER_BASE64_ENCODED=$(printf '%s' "${MONGO_DB_USER}" | base64 -w0)
MONGO_DB_PASSWORD_BASE64_ENCODED=$(printf '%s' "${MONGO_DB_PASSWORD}" | base64 -w0)
#
PTX_CONTRACT_URI="https://contract.visionstrust.com/"   # mandatory
PTX_CATALOG_URI="https://api.visionstrust.com/v1/"      # mandatory
PTX_CONSENT_URI="https://consent.visionstrust.com/v1"   # optional

IMAGES=("${BUILD_IMG}" "${CONTROL_IMG}" "${PDC_IMG}" "${MONGODB_IMG}" "${API_IMG}" "${SCHED_IMG}" "${CATALOG_IMG}")

# Applied PDC configuration
if [ "${USE_SANDBOX}" = "true" ]; then
    USED_PDC_CONFIG="sandbox-cfg.json"
else
    USED_PDC_CONFIG="dataspace-cfg.json"
fi

########################################################################################################################

# Worker namespace
WORKER="worker"

# REST-API
REST_API="rest-api"
API_PORT=8080
PREFIX="${PTX}/api/v1"
API_CRED_NAME="api-basic-auth"
API_LIVE_PATH="healthz"

# Scheduler
SCHEDULER="scheduler"
SCHEDULER_METHOD="genetic"
SCHEDULER_REF="${PTX}-${SCHEDULER}"
SCHEDULER_PORT=8080
SCHEDULER_LIVE_PATH="healthz"

# Controller
CONTROLLER="controller"
CNTR_PORT=8080
CNTR_LIVE_PATH="healthz"

# Builder
BUILDER=builder
BUILD_PORT=9999
BUILD_TIMEOUT=600

########################################################################################################################

### Worker deployment configs
BATCHED="true"
PARALLEL="true"

# Demo configuration
#
DP0="data-processor-0"
if [ "${LOCAL_SETUP}" = "true" ]; then
        #DP0_DATA_SRC="http://host.k3d.internal:8888/dp0/train_data.npz"
        DP0_DATA_METHOD="HTTPS"
        DP0_DATA_SRC="https://host.k3d.internal:4443/dataset/dp0/train_data.npz"
    else
        #DP0_DATA_METHOD="HTTPS"
        #DP0_DATA_SRC="https://cloud-26952.vm.fured.cloud.bme.hu:9443/dataset/dp0/train_data.npz"
        DP0_DATA_METHOD="PTX"
        DP0_DATA_SRC="ptx://exchange"
fi
DP0_IMG="ghcr.io/alelevente/data_processor:2.0"
DP0_MLFLOW_INT="http://localhost:5000"
DP0_MLFLOW_ORG="http://${DP0}.${PTX}.svc.cluster.local:5000"
#
DP1="data-processor-1"
if [ "${LOCAL_SETUP}" = "true" ]; then
        #DP1_DATA_SRC="http://host.k3d.internal:8888/dp1/train_data.npz"
        DP1_DATA_METHOD="HTTPS"
        DP1_DATA_SRC="https://host.k3d.internal:4443/dataset/dp1/train_data.npz"
    else
        #DP1_DATA_METHOD="HTTPS"
        #DP1_DATA_SRC="https://cloud-26952.vm.fured.cloud.bme.hu:9443/dataset/dp1/train_data.npz"
        DP1_DATA_METHOD="PTX"
        DP1_DATA_SRC="ptx://exchange"
fi
DP1_IMG="ghcr.io/alelevente/data_processor:2.0"
DP1_MLFLOW_INT="http://localhost:5000"
DP1_MLFLOW_ORG="http://${DP1}.${PTX}.svc.cluster.local:5000"
#
AGG1="aggregator-1"
AGG1_IMG="ghcr.io/alelevente/aggregator:2.0"
#
AGG2="aggregator-2"
AGG2_IMG="ghcr.io/alelevente/aggregator:2.0"
#
AGG="aggregator-top"
AGG_IMG="ghcr.io/alelevente/top-level-aggregator:2.0"
AGG_MLFLOW_INT="http://localhost:5000/worker/${AGG}"
AGG_MLFLOW_ORG="http://${AGG}.${PTX}.svc.cluster.local:5000"
AGG_MLFLOW_EXT="https://${GW_HOST}/worker/${AGG}"
#
ORCH="orchestrator"
ORCH_IMG="ghcr.io/alelevente/orchestrator:2.0"