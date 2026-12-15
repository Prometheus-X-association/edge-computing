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
set -euo pipefail

ROOT_DIR=$(readlink -f "$(dirname "${BASH_SOURCE[0]}")/..")
source "${ROOT_DIR}/scripts/helper.sh"
source "${ROOT_DIR}/creds/exchange.env"

########################################################################################################################

PDC_REPO=https://github.com/Prometheus-X-association/dataspace-connector.git
PDC_VERSION="main"
PDC_IMG="dataspace-connector"
#PDC_DIR="${HOME}/pdc"

########################################################################################################################

LOG "Setup Dataspace Connector (PDC) in <${PDC_ENV}> mode"

if [ -z "${PDC_DIR:-}" ]; then
    PDC_DIR=$(readlink -f "$(dirname "$0")/../pdc")
fi
rm -rf "${PDC_DIR}" && mkdir -vp "${PDC_DIR}"
echo "Used dir for PDC: ${PDC_DIR}"

log "Pull PDC source with version: ${PDC_VERSION}..."
git clone "${PDC_REPO}" "${PDC_DIR}"
pushd "${PDC_DIR}"
    git switch --detach "v${PDC_VERSION}"
popd

########################################################################################################################

log "Remove old PDC images..."
docker image ls -qf "reference=${PDC_IMG}" | xargs -r docker rmi -f

########################################################################################################################

if ! grep -q "install -g pnpm@" <"${PDC_DIR}/docker/app/Dockerfile"; then
    log "Adjust older PDC's docker image to use frozen-lockfile correctly..."
    cat <<'EOF' >"${PDC_DIR}/docker/app/Dockerfile"
################ Changed for exchange deployment ################
# Use the official Node.js image as base image
FROM node:22
ARG ENV
ENV ENV=$ENV

# Install pnpm globally
RUN npm install -g pnpm@9.15.5

# Create app directory
RUN mkdir -p /usr/src/app
WORKDIR /usr/src/app

COPY package.json .

## Bundle app source
COPY . .

RUN chmod +x ./docker/scripts/start.sh

RUN rm -f node_modules
RUN rm -f /src/logs

RUN mkdir -p /src/logs
RUN mkdir -p /src/keys

# Install app dependencies
RUN pnpm install --frozen-lockfile --ignore-scripts

# Expose the port on which the app will run
EXPOSE 3000

CMD ["./docker/scripts/start.sh", "$ENV"]
EOF
    ls -alht "${PDC_DIR}/docker/app/Dockerfile"
    grep --color=always "pnpm" "${PDC_DIR}/docker/app/Dockerfile"
    echo
fi

########################################################################################################################

if ! grep -q "trap" <"${PDC_DIR}/docker/scripts/start.sh"; then
    log "Adjust older PDC's docker init script to handle termination signals correctly..."
    cat <<'EOF' >"${PDC_DIR}/docker/scripts/start.sh"
#!/usr/bin/env bash
################ Changed for exchange deployment ################
set -e
trap 'echo "Caught stop signal! Exiting..."; exit 0;' INT TERM
trap 'echo "Caught error! Exiting..."; exit 1;' ERR

if [ "$ENV" = 'development' ]; then
  npm run dev --development &
else
  npm run build && npm run start &
fi

wait ${!}
EOF
    ls -alht "${PDC_DIR}/docker/scripts/start.sh"
    grep --color=always "trap" "${PDC_DIR}/docker/scripts/start.sh"
    echo
fi

########################################################################################################################

if [ "${PDC_VERSION}" != "main" ] && ver_le "${PDC_VERSION}" "1.11.0"; then
    log "Update PDC's dpdc dependency..."
    sed -i -E 's|("dpcp-library": "[^"]+)(",)|\1#1.4.3\2|g' "${PDC_DIR}/package.json"
    ls -alht "${PDC_DIR}/package.json"
    grep --color=always "dpcp-library" "${PDC_DIR}/package.json"
    echo

    sed -i -e 's|--frozen-lockfile|--no-frozen-lockfile|g' "${PDC_DIR}/docker/app/Dockerfile"
    ls -alht "${PDC_DIR}/docker/app/Dockerfile"
    grep --color=always "frozen-lockfile" "${PDC_DIR}/docker/app/Dockerfile"
    echo
fi
########################################################################################################################

log "Create config files..."
cat <<EOF >"${PDC_DIR}/src/config.${PDC_ENV}.json"
{
    "endpoint": "",
    "serviceKey": "",
    "secretKey": "",
    "catalogUri": "",
    "contractUri": "",
    "consentUri": "",
    "credentials": [],
    "expressLimitSize": "",
    "serviceChainAdapter": false,
    "serviceChainAdapterTimeout": 0
}
EOF
ls -alht "${PDC_DIR}/src/config.${PDC_ENV}.json"

cat <<EOF >"${PDC_DIR}/.env.${PDC_ENV}"
NODE_ENV=${PDC_ENV}
PORT=3000

SESSION_SECRET=$(openssl rand -base64 32 | tr -d /=+ | cut -c -16)
SESSION_COOKIE_EXPIRATION=24000

MONGO_URI=
MONGO_INITDB_ROOT_USERNAME=
MONGO_INITDB_ROOT_PASSWORD=

# Logs
WINSTON_LOGS_MAX_FILES=14d
WINSTON_LOGS_MAX_SIZE=20m

#jwt
JWT_BEARER_TOKEN_EXPIRATION=3h
JWT_REFRESH_TOKEN_EXPIRATION=1d

# Exchange Trigger
EXCHANGE_TRIGGER_API_KEY=

# Exchange Timeout in seconds
EXCHANGE_TIMEOUT=120
EOF
ls -alht "${PDC_DIR}/.env.${PDC_ENV}"

########################################################################################################################

log "Build PDC..."
docker build -f "${PDC_DIR}/docker/app/Dockerfile" \
             -t "${PDC_IMG}:${PDC_VERSION}" \
             -t "${PDC_IMG}:latest" \
             --build-arg "ENV=${PDC_ENV}" \
             --pull \
             "${PDC_DIR}"

docker images -f "reference=*dataspace-connector*" --no-trunc

########################################################################################################################

echo -e "\nDone."