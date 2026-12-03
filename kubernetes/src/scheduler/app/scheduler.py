#!/usr/bin/env python3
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
import asyncio
import json
import typing

import kopf
from kubernetes import client

from config import load_k8s_config, load_operator_config
from strategy import SchedulerStrategy
from utils.convert import convert_topo_to_nx, convert_pod_to_nx
from utils.helpers import nx_graph_to_str
from utils.k8s import assign_pod_to_node


########################################################################################################################

@kopf.on.startup(errors=kopf.ErrorsMode.PERMANENT)
async def setup(settings: kopf.OperatorSettings,
                memo: kopf.Memo,
                logger: kopf.Logger,
                **_: typing.Any) -> None:
    await asyncio.gather(
        load_k8s_config(logger=logger),
        load_operator_config(settings=settings, memo=memo, logger=logger)
    )


########################################################################################################################

@kopf.index(group='', version='v1', plural='nodes',
            when=lambda body, **_: body['spec'].get('unschedulable', 'False') != 'True')
async def nodes(name: str,
                body: kopf.Body,
                status: kopf.Status,
                **_: typing.Any) -> dict[str, client.V1Node] | None:
    """
    index: node_name: [V1Node]
    """
    if (status := client.V1NodeStatus.model_validate(status)) and status.conditions:
        for condition in status.conditions:
            if condition.type == 'Ready' and condition.status == 'True':
                return {name: client.V1Node.model_validate(body, extra='allow')}
    return None


@kopf.index(group='', version='v1', plural='pods', field='spec.nodeName', value=kopf.PRESENT)
async def pods(body: kopf.Body,
               status: kopf.Status,
               **_: typing.Any) -> dict[str, client.V1Pod] | None:
    """
    index: node_name: [V1Pod, V1Pod, ...]
    """
    if (status := client.V1PodStatus.model_validate(status)) and status.conditions:
        if status.phase == 'Running':
            pod = client.V1Pod.model_validate(body)
            if pod.spec and pod.spec.node_name:
                return {pod.spec.node_name: pod}
    return None


########################################################################################################################


@kopf.on.event(group='', version='v1', plural='pods', field='status.phase', value='Pending',
               when=lambda spec, memo, **_: spec.get('schedulerName') == memo.CONFIG['scheduler'],
               id="scheduler")
async def schedule_pending_worker(event: kopf.RawEvent,
                                  memo: kopf.Memo,
                                  nodes: kopf.Index,
                                  pods: kopf.Index,
                                  logger: kopf.Logger,
                                  **_: typing.Any) -> None:
    pod = client.V1Pod.model_validate(event['object'], extra='allow')
    logger.debug(f"Received event: {event['type']} {pod.kind}[{pod.metadata.name}] --> "
                 f"{pod.status.phase} on node: {pod.spec.node_name}")
    if event['type'] != 'ADDED':
        return
    logger.debug("=" * 100)
    logger.info(f"Pod[{pod.metadata.name}] in namespace[{pod.metadata.namespace}] "
                f"with scheduler[{pod.spec.scheduler_name if pod.spec else None}] detected!")
    ####
    logger.info(f"Scheduling pod[{pod.metadata.name}] with method: {memo.CONFIG['method']}")
    topo_nx = await convert_topo_to_nx(nodes=nodes, pods=pods)
    logger.info(f"Collected topology info: {topo_nx}")
    logger.debug(f"{topo_nx.name}:\n{nx_graph_to_str(topo_nx)}")
    pod_nx = convert_pod_to_nx(pod=pod)
    logger.info(f"Collected Pod info: {pod_nx}")
    logger.debug(f"{pod_nx.name}:\n{nx_graph_to_str(pod_nx)}")
    try:
        method = SchedulerStrategy.StrategyAlgorithm(memo.CONFIG['method'])
        scheduler_algorithm = SchedulerStrategy().get_algorithm(method)
        alg_params = memo.CONFIG['params'].get(method.value, {})
    except KeyError as ex:
        kopf.exception(event['object'],
                       reason="Exception",
                       message=f"Unknown scheduler method: {memo.CONFIG['method']} by value: ",
                       exc=ex)
        raise kopf.PermanentError(f"Unknown scheduler method: {memo.CONFIG['method']}") from ex
    logger.info(f"Initiate node selection with strategy: {method}")
    logger.debug(f"Used parameters: {alg_params}")
    node_id = scheduler_algorithm(topo=topo_nx, pod=pod_nx, **alg_params)
    if node_id is None:
        logger.error(f"No feasible node is found by scheduling strategy: {method.name}!")
        if memo.CONFIG.get('fallback'):
            logger.info(f"Falling back to {memo.CONFIG['fallback']}!")
            try:
                method = SchedulerStrategy.StrategyAlgorithm(memo.CONFIG['fallback'])
                scheduler_algorithm = SchedulerStrategy().get_algorithm(method)
                alg_params = memo.CONFIG['params'].get(method.value, {})
            except KeyError as ex:
                kopf.exception(event['object'],
                               reason="Exception",
                               message=f"Unknown scheduler method: {memo.CONFIG['method']} by value:",
                               exc=ex)
                raise kopf.PermanentError(f"Unknown scheduler method: {memo.CONFIG['fallback']}") from ex
            logger.info(f"Initiate node selection for strategy: {method}")
            logger.debug(f"Used parameters: {alg_params}")
            node_id = scheduler_algorithm(topo=topo_nx, pod=pod_nx, **alg_params)
            if node_id is None:
                logger.error(f"No feasible node is found by fallback strategy: {method}!")
        if node_id is None:
            kopf.event(event['object'],
                       type="Error",
                       reason="NoResultFound",
                       message=f"No feasible node is found by fallback strategy: {method}!")
        return
    selected_node_name = str(topo_nx.nodes[node_id]["metadata"]["name"])
    logger.info(f"Selected node name: {selected_node_name}")
    # TODO - wait for all PVC to be bounded before pod assignment
    try:
        status = assign_pod_to_node(pod=pod, node_meta=topo_nx.nodes[node_id]['metadata'])
        kopf.info(event["object"],
                  reason="Scheduled",
                  message=f"Successfully assigned {pod.metadata.namespace}/{pod.metadata.name} to {node_id} "
                          f"by scheduler: {memo.CONFIG['scheduler']}[{method}]")
        logger.debug(f"Received response:\n{status.to_str()}")
        logger.info(f"Scheduling result on node: {node_id} --> {status.status}")
    except client.ApiException as ex:
        kopf.exception(event['object'], reason=ex.reason, message=json.loads(str(ex.body)).get("message"), exc=ex)
        logger.error(f"Error received:\n{ex}")
    ###
    logger.debug("=" * 100)
