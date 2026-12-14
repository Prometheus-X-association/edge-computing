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
import json
import logging
import typing

import urllib3
from kubernetes import client

from utils.helpers import deep_filter

log = logging.getLogger(__name__)


def assign_pod_to_node(pod: client.V1Pod, node_meta: dict[str, typing.Any]) -> client.V1Status | None:
    """
    
    :param pod:
    :param ns:
    :param node_meta:
    :param scheduler:
    :param method: 
    :return: 
    """
    log.info(f"Assigning pod[{pod.metadata.name}] to node[{node_meta["name"]}]...")
    binding_body = client.V1Binding(metadata=client.V1ObjectMeta(name=pod.metadata.name,
                                                                 namespace=pod.metadata.namespace),
                                    target=client.V1ObjectReference(api_version=node_meta['api_version'],
                                                                    kind=node_meta['kind'],
                                                                    name=node_meta['name'],
                                                                    namespace=None,
                                                                    resource_version=node_meta['resource_version'],
                                                                    uid=node_meta['uid']))
    log.debug(f"Created binding body:\n{json.dumps(deep_filter(binding_body.to_dict()), indent=4, default=str)}")
    with client.ApiClient() as api_client:
        api = client.CoreV1Api(api_client=api_client)
        # Disable automatic response deserialization to bypass issue: https://github.com/kubernetes-client/python/issues/825
        obj = api.create_namespaced_binding(namespace=str(pod.metadata.namespace), body=binding_body,
                                            _preload_content=False)
        obj: urllib3.HTTPResponse
    return client.V1Status.model_validate_json(obj.read(decode_content=True))
