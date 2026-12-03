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
import copy
import itertools
import logging
import pathlib
import typing

import kopf
import networkx as nx
from kubernetes import client

from utils.helpers import str2bool, cpu2int, bits2int, none2str

log = logging.getLogger(__name__)

LABEL_NODE_WORKER = 'node-role.kubernetes.io/worker'
LABEL_PDC_ENABLED = 'connector.dataspace.ptx.org/enabled'
LABEL_PZ_PREFIX = 'privacy-zone.dataspace.ptx.org/'
LABEL_DISK_PREFIX = "hardware/disktype"
LABEL_GPU_SUPPORT = "accelerator/gpu"
DEF_PZ = "default"

RESOURCES = ('cpu', 'memory', 'storage')
CAPABILITIES = ('ssd', 'gpu')


def __create_pod_data(pod: client.V1Pod) -> dict[str, typing.Any]:
    """

    :param pod:
    :return:
    """
    pod_data: dict[str, typing.Any] = {
        'priority': int(pod.spec.priority) if pod.spec and pod.spec.priority else None,
        'demand': {
            'cpu': sum(cpu2int(c.resources.requests.get('cpu', 0))
                       for c in pod.spec.containers if c.resources and c.resources.requests),
            'memory': sum(bits2int(c.resources.requests.get('memory', 0))
                          for c in pod.spec.containers if c.resources and c.resources.requests),
            'storage': 0,  # Not supported directly in K8s
            'ssd': pod.spec.node_selector.get(LABEL_DISK_PREFIX) == 'ssd' if pod.spec.node_selector else False,
            'gpu': str2bool(pod.spec.node_selector.get(LABEL_GPU_SUPPORT) if pod.spec.node_selector else False)
        },
        'prefer': {
            'cpu': sum(cpu2int(c.resources.limits.get('cpu', 0) if c.resources and c.resources.limits else 0)
                       for c in pod.spec.containers if c.resources and c.resources.limits),
            'memory': sum(bits2int(c.resources.limits.get('memory', 0))
                          for c in pod.spec.containers if c.resources and c.resources.limits),
            # EmptyDir(default) counts from ephemeral storage, EmptyDir("Memory") allocates memory (tmpfs)
            'storage': sum(bits2int(v.empty_dir.size_limit) if v.empty_dir.size_limit else 0 for v in pod.spec.volumes
                           if pod.spec.volumes and v.empty_dir and v.empty_dir.medium != "Memory"),
            'ssd': pod.metadata.annotations.get(LABEL_DISK_PREFIX) == 'ssd' if pod.metadata.annotations else False,
            'gpu': str2bool(pod.metadata.annotations.get(LABEL_GPU_SUPPORT) if pod.metadata.annotations else False)
        },
        'zone': [s.removeprefix(LABEL_PZ_PREFIX) for s, v in pod.spec.node_selector.items()
                 if s.startswith(LABEL_PZ_PREFIX) and str2bool(v)] if pod.spec.node_selector else [],
        'collocated': str2bool(pod.spec.node_selector.get(LABEL_PDC_ENABLED)) if pod.spec.node_selector else False,
        'metadata': {
            'api_version': "v1",
            'kind': "Pod",
            'name': pod.metadata.name,
            'namespace': pod.metadata.namespace,
            'resource_version': pod.metadata.resource_version,
            'uid': pod.metadata.uid,
            'labels': copy.deepcopy(pod.metadata.labels),
            'info': {
                'creation_timestamp': pod.metadata.creation_timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                'node': none2str(pod.spec.node_name),
                'scheduler': pod.spec.scheduler_name,
                'status': pod.status.phase,
                'ip': none2str(pod.status.pod_ip)
            }
        }
    }
    if pod.spec.affinity and pod.spec.affinity.node_affinity:
        if ((reqs := pod.spec.affinity.node_affinity.required_during_scheduling_ignored_during_execution)
                and reqs.node_selector_terms):
            # Default scheduler OR the different terms, here it is ANDed!
            if len(reqs.node_selector_terms) > 1:
                log.warning("Multiple node affinity requests detected! "
                            "Considering AND relations between them instead of OR relations (kubernetes default)!")
            for term in reqs.node_selector_terms:
                if term.match_expressions:
                    for exp in term.match_expressions:
                        if not exp.values:
                            continue
                        if exp.key.startswith(LABEL_PZ_PREFIX) and exp.operator == 'In' and str2bool(exp.values[0]):
                            if (zone := exp.key.removeprefix(LABEL_PZ_PREFIX)) not in pod_data['zone']:
                                pod_data['zone'].append(zone)
                        elif exp.key == LABEL_PDC_ENABLED and exp.operator == 'In' and str2bool(exp.values[0]):
                            pod_data['collocated'] = True
                        elif exp.key == LABEL_DISK_PREFIX and exp.operator == 'In' and 'SSD' in map(str.upper,
                                                                                                    exp.values):
                            pod_data['demand']['ssd'] = True
                        elif exp.key == LABEL_GPU_SUPPORT and exp.operator == 'In' and str2bool(exp.values[0]):
                            pod_data['demand']['gpu'] = True
        if prefs := pod.spec.affinity.node_affinity.preferred_during_scheduling_ignored_during_execution:
            for pref in prefs:
                if pref.preference.match_expressions:
                    for exp in pref.preference.match_expressions:
                        if not exp.values:
                            continue
                        if exp.key == LABEL_DISK_PREFIX and exp.operator == 'In' and 'SSD' in map(str.upper,
                                                                                                  exp.values):
                            pod_data['prefer']['ssd'] = True
                        elif exp.key == LABEL_GPU_SUPPORT and exp.operator == 'In' and str2bool(exp.values[0]):
                            pod_data['prefer']['gpu'] = True
    if not pod_data['zone']:
        log.warning(f"No privacy zone in Pod[{pod.metadata.name}]! Adding pod to default zone: {DEF_PZ}")
        pod_data['zone'].append(DEF_PZ)
    # TODO - also consider rules in pod's PVC node affinity
    return pod_data


def convert_pod_to_nx(pod: client.V1Pod) -> nx.Graph:
    """

    :param pod:
    :return:
    """
    log.info(f"Converting pod: {pod.metadata.name}...")
    pod_obj = nx.Graph(name='Pod')
    pod_obj.add_node(pod.metadata.name, **__create_pod_data(pod=pod))
    return pod_obj


def __post_process_topo(topo_obj: nx.Graph) -> nx.Graph:
    """

    :param topo_obj:
    :return:
    """
    for node in topo_obj:
        nres = copy.deepcopy(topo_obj.nodes[node]['capacity'])
        for pod, pdata in topo_obj.nodes[node]['pod'].items():
            for r in RESOURCES:
                nres[r] = max(0, nres.get(r, 0) - max(pdata['demand'].get(r, 0), pdata['prefer'].get(r, 0)))
        topo_obj.nodes[node]['resource'] = nres
    return topo_obj


async def convert_topo_to_nx(nodes: kopf.Index, pods: kopf.Index) -> nx.Graph:
    """
    """
    log.info(f"Converting current topology...")
    topo_obj = nx.Graph(name='Topology')
    for i, node in enumerate(itertools.chain.from_iterable(nodes.values()), start=1):
        node_data = {
            'resource': {},  # Placeholder for calculating available resources in post process
            'capacity': {
                'cpu': int(cpu2int(node.status.allocatable['cpu']) * 1e3),
                'memory': bits2int(node.status.allocatable.get('memory', 0)),
                'storage': bits2int(node.status.allocatable.get('ephemeral-storage', 0))
            },
            'zone': [l.removeprefix(LABEL_PZ_PREFIX) if l.startswith(LABEL_PZ_PREFIX) else DEF_PZ
                     for l, v in node.metadata.labels.items()
                     if l.startswith(LABEL_PZ_PREFIX) or l.startswith(LABEL_NODE_WORKER)],
            'pdc': str2bool(node.metadata.labels.get(LABEL_PDC_ENABLED)),
            'capability': {
                "ssd": node.metadata.labels.get(LABEL_DISK_PREFIX) == 'ssd',
                "gpu": str2bool(node.metadata.labels.get(LABEL_GPU_SUPPORT)),
            },
            'pod': {p.metadata.name: __create_pod_data(p) for p in pods.get(str(node.metadata.name), [])
                    if p.status.phase == "Running"},
            'metadata': {
                'api_version': "v1",
                'kind': "Node",
                'name': node.metadata.name,
                'resource_version': node.metadata.resource_version,
                'uid': node.metadata.uid,
                'info': {
                    'architecture': node.status.node_info.architecture,
                    'os': node.status.node_info.operating_system,
                    'kernel': node.status.node_info.kernel_version,
                    'ip': ",".join(a.address for a in node.status.addresses if a.type == 'InternalIP')
                }
            }
        }
        topo_obj.add_node(node.metadata.name, **node_data)
    # TODO - add links (full mesh?) and link metrics
    __post_process_topo(topo_obj)
    return topo_obj


def __parse_pod_data(pod_data: dict[str, typing.Any]) -> dict[str, typing.Any]:
    pod_data['collocated'] = bool(pod_data['collocated'])
    for const in ('demand', 'prefer'):
        for attr in ('ssd', 'gpu'):
            pod_data[const][attr] = bool(pod_data[const][attr])
    return pod_data


def read_pod_from_file(filename: str | pathlib.Path) -> nx.Graph:
    """

    :param filename:
    :return:
    """
    g = nx.read_gml(filename)
    for _, pod_data in g.nodes.data():
        __parse_pod_data(pod_data)
    return g


def read_topo_from_file(filename: str | pathlib.Path) -> nx.Graph:
    """

    :param filename:
    :return:
    """
    topo = nx.read_gml(filename)
    for node in topo:
        topo.nodes[node]["pdc"] = bool(topo.nodes[node]["pdc"])
        for k, v in topo.nodes[node]['capability'].items():
            topo.nodes[node]['capability'][k] = bool(v)
        for pod in topo.nodes[node]['pod'].values():
            pod['collocated'] = bool(pod['collocated'])
            for const in ('demand', 'prefer'):
                for attr in ('ssd', 'gpu'):
                    pod[const][attr] = bool(pod[const][attr])
    return topo
