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

log "${SANDBOX^^}"
${KCTL} -n "${SANDBOX}" get all --ignore-not-found
log "${PTX^^}"
${KCTL} -n "${PTX}" get secrets,configmaps,deployments --ignore-not-found -L edge.dataspace.ptx.org/tier
echo
${KCTL} -n "${PTX}" get pods,services,middlewares,ingresses,resourcequota -o wide --ignore-not-found \
                        -L edge.dataspace.ptx.org/tier
log "${WORKER^^}"
${KCTL} -n "${WORKER}" get secrets,pods,jobs,services,middlewares,ingresses,resourcequota -o wide --ignore-not-found \
                        -L edge.dataspace.ptx.org/tier
echo
${KCTL} -n "${WORKER}" get pews -o wide --ignore-not-found
echo
${KCTL} events -A | tail -n30

########################################################################################################################