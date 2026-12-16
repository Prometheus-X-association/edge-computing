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
set -eou pipefail

source "$(readlink -f "$(dirname "$0")/../cfg/config.sh")"

LOG "Run joint Edge Computing -- AI Training (BB-01/02) demo..."

########################################################################################################################

if [ "${LOCAL_SETUP}" = "true" ]; then
    warning "Setup is configured for local datasource!"
fi

_REST_API_URL="https://${CLUSTER_HOST}/${PTX}/${PREFIX}"
log ">>> Validating ${REST_API} availability on ${_REST_API_URL}/healthz"
curl -fSsL --location-trusted --cacert "${CA_DIR}/ca.crt" -u "${API_BASIC_USER}:${API_BASIC_PASSWORD}" -o /dev/null \
                                                                            "https://${CLUSTER_HOST}/${PTX}/${PREFIX}/healthz"
echo -e "Validation successful!\n"

########################################################################################################################

function deploy_worker(){
    _WKR="${1:?}"

    if [ "${BATCHED}" != "true" ]; then
        log "Initiate ${_WKR}..."
        #${KCTL} apply -f=<(envsubst <"rsc/worker-${DP0}-deployment.yaml" )
        #${KCTL} apply -f=<(envsubst <"worker/${DP0}.yaml" )
        _WRK_REQ_BODY=$(envsubst <"${SCRIPT_DIR}/request/${_WKR}.json")
        echo "Prepared body:" && echo "${_WRK_REQ_BODY}" | jq -r .
        echo -e "\nReceived response:"
        curl -SsL --fail-with-body -X PUT "https://${CLUSTER_HOST}/${PTX}/${PREFIX}/workers/${_WKR}" \
                                    --cacert "${CA_DIR}/ca.crt" -u "${API_BASIC_USER}:${API_BASIC_PASSWORD}" \
                                    -H "Content-Type: application/json" \
                                    -H 'Accept: application/json' \
                                    --data-binary @<(echo "${_WRK_REQ_BODY}" | jq -c .) | jq
    fi
}

function deploy_worker_batch() {
    if [ "${BATCHED}" = "true" ]; then
        warning "Setup is configured to use worker batch deployment!"
        log ">>> Batch processing mode: parallel=${PARALLEL:-false}"
        log "Initiate Worker batch..."
        REQ_BODY="$(find "${SCRIPT_DIR}/request/" -type f -name "*.json" -print0 | xargs -0 jq -s '.' | envsubst)"
        echo "Prepared body:" && echo "${REQ_BODY}" | jq -r .
        echo -e "\nReceived response:"
        curl -SsL --fail-with-body \
            -X POST "https://${CLUSTER_HOST}/${PTX}/${PREFIX}/workers/batch?parallel=${PARALLEL}&timeout=${BUILD_TIMEOUT}" \
            --cacert "${CA_DIR}/ca.crt" -u "${API_BASIC_USER}:${API_BASIC_PASSWORD}" \
            -H "Content-Type: application/json" \
            -H 'Accept: application/json' \
            --data-binary @<(echo "${REQ_BODY}" | jq -c .) | jq
    fi
}

function wait_for_worker() {
    _WKR="${1}"
    _INIT_COMPLETED="${2:-}"
    _WKR_NS="${WORKER:-$PTX}"

    log "Wait for ${_WKR}..."
    repeat_wait 5 ${KCTL} wait -n "${_WKR_NS}" --for="condition=Processed" "ptxedgeworker/${_WKR}"
    repeat_wait 5 ${KCTL} wait -n "${_WKR_NS}" --for="condition=Progressing" --timeout="5s" "deployment/${_WKR}"
    repeat_wait 5 ${KCTL} wait -n "${_WKR_NS}" --for="condition=PodReadyToStartContainers" pods \
                                                --timeout="${BUILD_TIMEOUT}s" -l "app.kubernetes.io/name=${_WKR}"
    sleep 1
    ${KCTL} logs -n "${_WKR_NS}" -f --prefix --tail=-1 -l "app.kubernetes.io/name=${_WKR}" -c builder

    log "Waiting for worker: $(kubectl get pods -n "${_WKR_NS}" -l "app.kubernetes.io/name=${_WKR}" \
                                                    -o=jsonpath='{range .items[*]} | {.metadata.name}') to set up..."
    ${KCTL} wait -n "${_WKR_NS}" --for="condition=Available" --timeout="${BUILD_TIMEOUT}s" "deployment/${_WKR}"
    (kubectl logs -n "${_WKR_NS}" -f --prefix -c worker --tail=-1 --pod-running-timeout=20s \
                            -l "app.kubernetes.io/name=${_WKR}" &) | timeout "${TIMEOUT}" grep -m1 "${_INIT_COMPLETED}"
    echo "Watching for <ready> state...."
    curl -SsL --fail-with-body -X GET "https://${CLUSTER_HOST}/${PTX}/${PREFIX}/workers/${_WKR}/watcher?state=ready&timeout=10" \
                                --cacert "${CA_DIR}/ca.crt" -u "${API_BASIC_USER}:${API_BASIC_PASSWORD}" \
                                -H 'Accept: application/json' | jq
    echo
    ${KCTL} get -A all,ingress -l "app.kubernetes.io/name=${_WKR}"
}

function wait_for_exposed() {
    _WKR="${1}"
    _PATH="${2:-}"
    _WKR_NS="${WORKER:-$PTX}"

    log "Waiting for ingress: $(kubectl get ingress -n "${_WKR_NS}" -l "app.kubernetes.io/name=${_WKR}" \
                                                    -o=jsonpath='{range .items[*]} | {.metadata.name}') to set up..."
    sleep 5
    ${KCTL} wait -n "${_WKR_NS}" --for=jsonpath='{.status.loadBalancer.ingress[].ip}' \
                                    --timeout="${TIMEOUT}s" "ingress/${_WKR}"
    echo "Watching for <exposed> state...."
    curl -SsL --fail-with-body -X GET "https://${CLUSTER_HOST}/${PTX}/${PREFIX}/workers/${_WKR}/watcher?state=exposed&timeout=10" \
                                --cacert "${CA_DIR}/ca.crt" -u "${API_BASIC_USER}:${API_BASIC_PASSWORD}" \
                                -H 'Accept: application/json' | jq
    _URL="https://${CLUSTER_HOST}/${_WKR_NS}/${_WKR}${_PATH}"
    log ">>> ${_WKR} is available on ${_URL}"
    # Check if public port
    if jq -e '.spec.service.interfaces | any(.public)' "${SCRIPT_DIR}/request/${_WKR}.json" >/dev/null; then
        if jq -e '.spec.service.interfaces[] | select(.public) | .secured' "${SCRIPT_DIR}/request/${_WKR}.json" >/dev/null; then
            wget -O /dev/null -Sq -nv --ca-certificate="${CA_DIR}/ca.crt" \
                                    --user="${API_BASIC_USER}" --password="${API_BASIC_PASSWORD}" \
                                    --retry-on-http-error=500,502 --waitretry=2 --read-timeout=3 --tries=10 "${_URL}"
            # curl -v -u "${API_BASIC_USER}:${API_BASIC_PASSWORD}" \
            # -L --location-trusted "http://${LB_DOMAIN}:${LB_WEB_PORT}/${_WKR_NS}/${AGG}/"
        else
            wget -O /dev/null -Sq -nv --ca-certificate="${CA_DIR}/ca.crt" \
                                    --retry-on-http-error=500,502 --waitretry=2 --read-timeout=3 --tries=10 "${_URL}"
        fi
    else
        warning "Skip interface checking"
    fi
    echo -e "\n>>> ${_WKR} is also exposed on https://${PRIMARY_HOST}/${_WKR_NS}/${_WKR}${_PATH}"
    echo -e "\n>>> ${_WKR} is also exposed on https://${GW_HOST}/${_WKR_NS}/${_WKR}${_PATH}"
}

########################################################################################################################

deploy_worker_batch

deploy_worker "${DP0}"
wait_for_worker "${DP0}" "Application startup complete"

deploy_worker "${DP1}"
wait_for_worker "${DP1}" "Application startup complete"

deploy_worker "${AGG1}"
wait_for_worker "${AGG1}" "Application startup complete"

deploy_worker "${AGG2}"
wait_for_worker "${AGG2}" "Application startup complete"

deploy_worker "${AGG}"
wait_for_worker "${AGG}" "Application startup complete"
#wait_for_exposed "${AGG}"

deploy_worker "${ORCH}" "Application startup complete"
wait_for_worker "${ORCH}"
wait_for_exposed "${ORCH}" "/docs"

########################################################################################################################

echo -e "\nDone."