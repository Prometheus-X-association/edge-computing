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

########################################################################################################################

LOG "Cluster configuration"

echo "Use local cluster setup: ${LOCAL_SETUP}"
echo "Use sandbox for PTX core: ${USE_SANDBOX}"
echo "Install ptx-edge by Helm chart: ${USE_HELM}"
echo
${KCTL} config set-context --current --namespace "${PTX}"

########################################################################################################################

if [ "${USE_HELM}" = "true" ]; then
    LOG "Installing ptx-edge from Helm chart..."
    #envsubst <"${SCRIPT_DIR}/rsc/helm-values.tmp.yaml" >"${SCRIPT_DIR}/rsc/helm-values.yaml"
    helm install "${PTX}" "${ROOT_DIR}/deployment/ptx-edge/" \
                    --namespace="${PTX}" --create-namespace \
                    -f <(envsubst <"${SCRIPT_DIR}/rsc/helm-values.tmp.yaml") \
                    --set-file localRegistry.rootCAFileContent="${ROOT_DIR}/src/registry/.certs/ca/ca.crt" \
                    --debug --wait --timeout="${TIMEOUT}s"
fi

########################################################################################################################

if [ "${USE_HELM}" != "true" ] && [ "${USE_SANDBOX}" = "true" ]; then
    LOG "Setting up PTX-core sandbox..."
    ${KCTL} create namespace "${SANDBOX}"
    ${KCTL} -n "${SANDBOX}" apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-sandbox-catalog-pod.yaml")

    log "Waiting for sandbox: $(kubectl get -A pods -l app.kubernetes.io/name="${CATALOG}" -o name) to initialize..."
    ${KCTL} -n "${SANDBOX}" wait --for="condition=Ready" --timeout="${TIMEOUT}s" "pod/${CATALOG}"
    echo
    ${KCTL} -n "${SANDBOX}" get all -o wide -l "app.kubernetes.io/name=${CATALOG}"

    log ">>> PTX-core catalog is reachable on ${CATALOG_DNS}"
    ${KCTL} -n "${SANDBOX}" run --rm --restart=Never --image busybox:latest -ti "check" --command -- \
                        sh -c "nslookup ${CATALOG_DNS}; wget -T3 -qO- http://${CATALOG_DNS}:8888/__admin/health; echo"
fi

########################################################################################################################

if [ "${USE_HELM}" != "true" ]; then
    LOG "Setting up PTX-edge components..."
    ${KCTL} create namespace "${PTX}"
    #${KCTL} config set-context --current --namespace "${PTX}"
    #
    log "Set up registry configuration..."
    ${KCTL} create configmap registry-root-ca.crt --from-file="ca.crt=${ROOT_DIR}/src/registry/.certs/ca/ca.crt"
fi

########################################################################################################################

if [ "${USE_HELM}" != "true" ]; then
    log "Set up PDC configuration..."
    ${KCTL} apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-pdc-config.yaml")
    echo
    ${KCTL} get configmaps,secrets,serviceaccount,role,rolebinding,clusterrole,clusterrolebinding \
                                                                                    -l "app.kubernetes.io/name=${PDC}"
    log "Deploy per-zone PDCs"
    ${KCTL} apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-pdc-daemon.yaml")
    ${KCTL} get all,daemonset,ingress,middleware.traefik.io -l "app.kubernetes.io/name=${PDC}"
    echo
fi

log "Waiting for PDC instances:$(kubectl get pods -l app.kubernetes.io/name=connector \
                                                -o=jsonpath='{range .items[*]} | {.metadata.name}') to initialize..."
for pod in $(kubectl get pods -l app.kubernetes.io/name=connector -o jsonpath='{.items[*].metadata.name}'); do
    kubectl wait --for="condition=Initialized" --timeout="${TIMEOUT}s" "pod/${pod}"
done
#
${KCTL} wait --timeout="${TIMEOUT}s" "ds/connector" \
    --for=jsonpath='.status.numberReady'="$(kubectl get "ds/connector" -o=jsonpath='{.status.desiredNumberScheduled}')"

log "Waiting for PDC instances: $(kubectl get pods -l app.kubernetes.io/name=connector -o name) to set up..."
for pod in $(kubectl get pods -l app.kubernetes.io/name=connector -o jsonpath='{.items[*].metadata.name}'); do
    ( kubectl logs -f "pod/${pod}" -c connector --prefix & ) | timeout "${TIMEOUT}" grep -m1 "Server running on"
done

log "Waiting for PDC ingress:$(kubectl get ingress -l app.kubernetes.io/name=connector \
                                                    -o=jsonpath='{range .items[*]} | {.metadata.name}') to set up..."
sleep 10
for pz in ${PZ_DATA_0} ${PZ_DATA_1}; do
    zone_pdc=$(kubectl get pods -l app.kubernetes.io/name=connector -l "${LAB_PZ}/${pz}" --no-headers --ignore-not-found)
    if [ -z "${zone_pdc}" ]; then
        warning "Missing PDC instance for zone: ${pz}"
        continue
    fi
    ${KCTL} wait --for=jsonpath='{.status.loadBalancer.ingress[].ip}' --timeout="${TIMEOUT}s" "ingress/${PDC}-${pz}"
    _PDC_URL="https://${CLUSTER_HOST}/${PTX}/${pz}/${PDC}"
    log ">>> PDC is exposed on ${_PDC_URL}"
    wget --spider -S -nv --ca-certificate="${CA_DIR}/ca.crt" \
            --retry-on-http-error=500,502 --waitretry=2 --read-timeout=3 --tries=10 "${_PDC_URL}"
    echo
    curl -LSsk --fail-with-body "${_PDC_URL}" | grep "href" | head -n1
    echo
done

########################################################################################################################

if [ "${USE_HELM}" != "true" ]; then
    log "Deploy scheduler"
    ${KCTL} apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-edge-scheduler-deployment.yaml")
    ${KCTL} wait --for="condition=Available" --timeout="${TIMEOUT}s" "deployment/${SCHEDULER}"
    echo
    ${KCTL} get all -l "app.kubernetes.io/name=${SCHEDULER}"
fi

########################################################################################################################

if [ "${USE_HELM}" != "true" ]; then
    log "Deploy Controller"
    #kubectl apply -n ptx-edge -f "${ROOT_DIR}/src/controller/crd/peering-crd.yaml"
    #kubectl apply -n ptx-edge -f "${ROOT_DIR}/src/controller/crd/peering.yaml"
    ${KCTL} apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-edge-worker-crd.yaml")
    ${KCTL} apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-edge-controller-deployment.yaml")
    ${KCTL} wait --for="condition=Available" --timeout="${TIMEOUT}s" "deployment/${CONTROLLER}"
    echo
    ${KCTL} get all,crd -l "app.kubernetes.io/name=${CONTROLLER}"
fi

########################################################################################################################

if [ "${USE_HELM}" != "true" ]; then
    log "Deploy Builder"
    ${KCTL} apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-edge-builder-serviceaccount.yaml")
    echo
    ${KCTL} get serviceaccount,roles,rolebindings -l "app.kubernetes.io/name=${BUILDER}"
fi

########################################################################################################################

log "Waiting for Admission Controller to initiate quota status..."
_WKR_NS="${WORKER:-$PTX}"
${KCTL} wait --for=jsonpath='{.status.phase}'=Active --timeout="${TIMEOUT}s" "namespace/${_WKR_NS}"
repeat_wait 3 ${KCTL} wait -n "${_WKR_NS}" --for=jsonpath='{.status.used.count/ptxedgeworkers\.dataspace\.ptx\.org}' \
                                            --timeout="${TIMEOUT}s" resourcequota/worker-quota

########################################################################################################################

if [ "${USE_HELM}" != "true" ]; then
    log "Deploy REST-API"
    ${KCTL} apply -f=<(envsubst <"${SCRIPT_DIR}/rsc/ptx-edge-restapi-deployment.yaml" )
    ${KCTL} wait --for="condition=Available" --timeout="${TIMEOUT}s" "deployment/${REST_API}"
    echo
    ${KCTL} get all,ingress -l "app.kubernetes.io/name=${REST_API}"
fi

log "Waiting for API ingress:$(kubectl get ingress -l app.kubernetes.io/name="${REST_API}" \
                                                    -o=jsonpath='{range .items[*]} | {.metadata.name}') to set up..."
sleep 10
${KCTL} wait --for=jsonpath='{.status.loadBalancer.ingress[].ip}' --timeout="${TIMEOUT}s" "ingress/${REST_API}"

_REST_API_URL="https://${CLUSTER_HOST}/${PTX}/${PREFIX}/ui"
log ">>> ${REST_API} is available on ${_REST_API_URL}"
wget --spider -S -nv --ca-certificate="${CA_DIR}/ca.crt" --retry-on-http-error=500,502 --waitretry=2 \
            --read-timeout=3 --tries=10 --user="${API_BASIC_USER}" --password="${API_BASIC_PASSWORD}" "${_REST_API_URL}"
curl -Ss --fail-with-body --cacert "${CA_DIR}/ca.crt" -u "${API_BASIC_USER}:${API_BASIC_PASSWORD}" \
                                            "https://${CLUSTER_HOST}/${PTX}/${PREFIX}/version" | python3 -m json.tool
log ">>> ${REST_API} is also exposed on https://${PRIMARY_HOST}/${PTX}/${PREFIX}/ui\n
>>> ${REST_API} is also exposed on https://${GW_HOST}/${PTX}/${PREFIX}/ui"

########################################################################################################################

echo -e "\nDone."