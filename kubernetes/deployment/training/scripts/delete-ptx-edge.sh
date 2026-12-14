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

LOG "Tearing down PTX-edge deployment..."
if [ "${USE_HELM}" = "true" ]; then
    helm uninstall --namespace "${PTX}" "${PTX}" \
                    --debug --ignore-not-found \
                    --cascade=foreground --wait --timeout="${TIMEOUT}s"
    log "Delete ptx-edge namespace: ${PTX}"
    ${KCTL} delete namespace "${PTX}" || true
else
    ${KCTL} delete crd/ptxedgeworkers.dataspace.ptx.org || true
    ${KCTL} delete namespace "${PTX}" || true
    ${KCTL} delete pv --all || true
    #${KCTL} delete crd -l env=demo || true
    ${KCTL} delete namespace "${SANDBOX}" || true
fi

########################################################################################################################

echo -e "\nDone."