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

LOG "Shutting down demo setup..."
${KCTL} delete -A deployments,jobs,services,ingresses,middlewares --now \
                -l "ptxedgeworkers.dataspace.ptx.org/tier=worker" --ignore-not-found || true
${KCTL} delete -A pods --force \
                -l "ptxedgeworkers.dataspace.ptx.org/tier=worker" --ignore-not-found || true
${KCTL} delete -A ptxedgeworkers --now --wait=false \
                -l "ptxedgeworkers.dataspace.ptx.org/tier=worker" --ignore-not-found || true
${KCTL} delete events --all --now --wait=false --ignore-not-found || true

########################################################################################################################

echo -e "\nDone."