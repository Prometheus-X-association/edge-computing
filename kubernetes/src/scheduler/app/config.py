#!/usr/bin/env python3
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
import logging
import os
import pathlib
import typing

import kopf
from benedict import benedict
from kubernetes import config

from strategy import SchedulerStrategy

### Scheduler version
__version__ = '1.0.0'

### Globally available objects
ENV_PREFIX = "CFG_"
NS_CONFIG_FILE = "/var/run/secrets/kubernetes.io/serviceaccount/namespace"
DEF_WATCHED_NAMESPACE = kube_cfg_ns.read_text() if (
    kube_cfg_ns := pathlib.Path(NS_CONFIG_FILE).resolve(strict=False)).exists() else "ptx-edge"

# Required fields in the configuration
REQUIRED_FIELDS = ('method', 'fallback', 'namespace', 'scheduler')

CONFIG: dict[str, typing.Any] = {
    'scheduler': "ptx-edge-scheduler",
    'namespace': DEF_WATCHED_NAMESPACE,
    'method': SchedulerStrategy.StrategyAlgorithm.GENETIC.value,
    'fallback': SchedulerStrategy.StrategyAlgorithm.RANDOM.value,
    'params': {
        'genetic': {
            'tournament_ratio': 1.0,
            'pheno_groups': 2
        },
        'random': {
            'seed': 42
        }
    }
}


########################################################################################################################

def load_config_from_env():
    cfg = benedict(CONFIG)
    envvars = [(k, int(v)) if v.isnumeric() else (k, v) for k, v in os.environ.items() if k.startswith(ENV_PREFIX)]
    env_cfg = benedict.from_toml("\n".join(f'{k.removeprefix(ENV_PREFIX).replace('_', '.').lower()}="{v}"'
                                           for k, v in envvars))
    cfg.merge(env_cfg)
    if not all(map(lambda _p: cfg.get(_p) is not None, REQUIRED_FIELDS)):
        raise kopf.PermanentError(f"Missing one of the required configurations: {REQUIRED_FIELDS} from {cfg}!")
    return cfg


async def load_k8s_config(logger: kopf.Logger, **_) -> None:
    logger.info("Loading k8s in-cluster config...")
    try:
        config.load_incluster_config(try_refresh_token=True)
    except config.ConfigException as e:
        logger.error(f"Error loading Kubernetes API config:\n{e}")
        # sys.exit(os.EX_CONFIG)


class ExcludeProbesFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return 'GET /healthz ' not in record.getMessage()


async def load_operator_config(settings: kopf.OperatorSettings,
                               memo: kopf.Memo,
                               logger: kopf.Logger,
                               **_) -> None:
    logger.info("Loading operator configuration...")
    # PTX-edge/controller related configurations
    # Read config items from envvars dynamically using global default values
    logger.debug(f"Loading configuration from envvars[{ENV_PREFIX}*]...")
    memo.CONFIG = load_config_from_env()
    if not memo.CONFIG['namespace'] and (kube_cfg_ns := pathlib.Path(NS_CONFIG_FILE).resolve(strict=False)).exists():
        memo.CONFIG['namespace'] = kube_cfg_ns.read_text()
    logger.debug("Loaded configuration:\n" + str(memo.CONFIG.to_toml()))
    # Kopf-internal configurations
    settings.posting.loggers = False  # No auto-creating events from logs
    logging.getLogger('kubernetes.client.rest').setLevel(logging.WARNING)  # Disable k8s client dump logs
    logging.getLogger('urllib3.connectionpool').setLevel(logging.WARNING)  # Disable k8s client dump logs
    logging.getLogger('aiohttp.access').addFilter(ExcludeProbesFilter())  # Disable access/health logging
