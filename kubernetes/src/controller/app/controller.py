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
import functools
import pprint
import typing

import kopf

from model.notifier import WorkerNotifier, PatchingRequestInterrupt, WorkerHandlingState
from model.ptxedgeworker import PEW, PEWStatusOperatorItemHandler
from model.status import patch_processed, patch_ready, patch_exposed, patch_results, patch_succeeded, patch_failed
from resources.loader import load_and_create
from utils.config import load_k8s_config, load_operator_config, load_templates
from utils.helper import str2bool


########################################################################################################################

@kopf.on.startup(errors=kopf.ErrorsMode.PERMANENT)
async def setup(settings: kopf.OperatorSettings,
                memo: kopf.Memo,
                logger: kopf.Logger,
                **_: typing.Any) -> None:
    await asyncio.gather(
        load_k8s_config(logger=logger),
        load_operator_config(settings=settings, memo=memo, logger=logger),
        load_templates(logger=logger, memo=memo)
    )


########################################################################################################################


@kopf.on.create(*PEW.SELECTOR, id="operator")
async def create_ptxedgeworker_setup(body: kopf.Body,
                                     name: str,
                                     memo: kopf.Memo,
                                     patch: kopf.Patch,
                                     logger: kopf.Logger,
                                     **_: typing.Any) -> None:
    logger.debug("=" * 100)
    ####
    if "model" not in memo:
        logger.info(f"Parsing {PEW.kind} model...")
        memo.model = PEW.model_validate(body, strict=False)
        logger.debug(f"Parsed model:\n{memo.model.model_dump_json(indent=2)}")
    else:
        logger.info(f"Using cached {PEW.kind} model")
    ####
    if 'handlers' not in memo:
        memo.handlers = {}
        logger.info("Registering resource creating handlers...")
        if memo.model.spec.worker.config and memo.model.spec.worker.config.file:
            memo.handlers[PEWStatusOperatorItemHandler.CONFIG] = functools.partial(
                load_and_create(PEWStatusOperatorItemHandler.CONFIG),
                pew=memo.model)
        if 'PTX' in (memo.model.spec.data.src.method, memo.model.spec.worker.src.method):
            memo.handlers[PEWStatusOperatorItemHandler.BUILDER] = functools.partial(
                load_and_create(PEWStatusOperatorItemHandler.BUILDER),
                pew=memo.model)
        if memo.model.spec.service and memo.model.spec.service.interfaces:
            memo.handlers[PEWStatusOperatorItemHandler.SERVICE] = functools.partial(
                load_and_create(PEWStatusOperatorItemHandler.SERVICE),
                pew=memo.model)
            if public_port := next(filter(lambda i: i.public, memo.model.spec.service.interfaces), None):
                if public_port.stripped:
                    memo.handlers[PEWStatusOperatorItemHandler.MIDDLEWARE] = functools.partial(
                        load_and_create(PEWStatusOperatorItemHandler.MIDDLEWARE),
                        pew=memo.model)
                memo.handlers[PEWStatusOperatorItemHandler.INGRESS] = functools.partial(
                    load_and_create(PEWStatusOperatorItemHandler.INGRESS),
                    pew=memo.model)
        if memo.model.spec.service and memo.model.spec.service.enabled:
            memo.handlers[PEWStatusOperatorItemHandler.DEPLOYMENT] = functools.partial(
                load_and_create(PEWStatusOperatorItemHandler.DEPLOYMENT),
                pew=memo.model)
        else:
            memo.handlers[PEWStatusOperatorItemHandler.JOB] = functools.partial(
                load_and_create(PEWStatusOperatorItemHandler.JOB),
                pew=memo.model)
        logger.debug(f"Registered sub-handlers: {[k for k in memo.handlers.keys()]}")
    else:
        logger.debug(f"Processing cached sub-handlers: {[k for k in memo.handlers.keys()]}")
    ####
    await kopf.execute(fns=memo.handlers)
    ####
    del memo.handlers
    logger.info(f"{PEW.kind}[{name}] initiated successfully!")
    memo.state = WorkerHandlingState(memo.get("state", 0)) | WorkerHandlingState.CREATED
    patch.fns.append(patch_processed)
    logger.debug(f"[HANDLER] {memo.state}")
    kopf.info(body, reason="Initiated", message="Initiated successfully!")
    logger.debug("=" * 100)


########################################################################################################################

@kopf.index(*PEW.SELECTOR)
async def event_register(name: str,
                         memo: kopf.Memo,
                         logger: kopf.Logger,
                         **_: typing.Any) -> dict[str, typing.Any] | None:
    if WorkerHandlingState.INDEXED in memo.get('state', []):
        return None
    memo.state = WorkerHandlingState(memo.get("state", 0)) | WorkerHandlingState.INDEXED
    logger.info("[INDEX] Registering state notifier...")
    return {name: WorkerNotifier()}


@kopf.daemon(*PEW.SELECTOR, cancellation_timeout=1)
async def event_manager(name: str,
                        memo: kopf.Memo,
                        event_register: kopf.Index[str, WorkerNotifier],
                        stopped: kopf.DaemonStopped,
                        patch: kopf.Patch,
                        logger: kopf.Logger,
                        **_: typing.Any) -> None:
    if bool(patch):
        logger.debug("[DAEMON] Force-reload to apply remaining patches...")
        raise PatchingRequestInterrupt
    memo.state = WorkerHandlingState(memo.get("state", 0)) | WorkerHandlingState.MANAGED
    logger.debug(f"[DAEMON] {memo.get("state")}")
    if (notifier := next(iter(event_register[name]), None)) is None:
        raise kopf.TemporaryError("[DAEMON] State notifier is missing from index!", delay=3)
    else:
        notifier: WorkerNotifier
    while not stopped:
        tasks = set(notifier.generate_tasks())
        try:
            logger.info("[DAEMON] Waiting for notifications...")
            done, pending = await asyncio.wait(tasks,
                                               return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            logger.debug(f"[DAEMON] {done = }")
            logger.info(f"[DAEMON] Notified by events: {[t.get_name() for t in done]}")
            for task in done:
                match task.get_name():
                    case WorkerNotifier.EventType.READINESS:
                        memo.ready = not memo.get('ready')
                        logger.info(f"[DAEMON] Updating ready={memo.ready} status...")
                        patch.fns.append(functools.partial(patch_ready, value=memo.ready))
                        notifier.readiness.clear()
                    case WorkerNotifier.EventType.EXPOSED:
                        memo.exposed = not memo.get('exposed')
                        logger.info(f"[DAEMON] Updating exposed={memo.exposed} status...")
                        patch.fns.append(functools.partial(patch_exposed, value=memo.exposed))
                        notifier.exposed.clear()
                    case WorkerNotifier.EventType.SUCCEEDED:
                        memo.succeeded = not memo.get('succeeded')
                        logger.info(f"[DAEMON] Updating succeeded={memo.succeeded} status...")
                        patch.fns.append(functools.partial(patch_succeeded, value=memo.succeeded))
                        notifier.succeeded.clear()
                    case WorkerNotifier.EventType.FAILED:
                        memo.failed = not memo.get('failed')
                        logger.info(f"[DAEMON] Updating failed={memo.failed} status...")
                        patch.fns.append(functools.partial(patch_failed, value=memo.failed))
                        notifier.failed.clear()
                    case WorkerNotifier.EventType.RESULTS:
                        results = task.result()
                        logger.info(f"[DAEMON] Updating result={results} status...")
                        patch.fns.append(functools.partial(patch_results, results=results))
                    case _:
                        raise kopf.PermanentError("Unknown event type!")
            raise PatchingRequestInterrupt
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            logger.info("[DAEMON] State notifier cancelled!")
    memo.state &= ~WorkerHandlingState.MANAGED


########################################################################################################################

@kopf.on.event('apps', 'v1', 'deployments', field="status", value=kopf.PRESENT,
               labels={"ptxedgeworkers.dataspace.ptx.org/type": "managed"},
               id="watcher/deployments")
async def deployments_watcher(event: kopf.RawEvent,
                              memo: kopf.Memo,
                              event_register: kopf.Index[str, WorkerNotifier],
                              logger: kopf.Logger,
                              **_: typing.Any) -> None:
    if event['type'] == 'ADDED':
        logger.debug(f"[EVENT] Deployment event: {event['type']} detected!")
        return  # Skip initial state
    # noinspection typed-dict
    parent: str | None = next((owner.get('name') for owner in event['object']["metadata"].get('ownerReferences', [])
                               if owner.get('kind') == PEW.kind), None)
    if parent is None:
        raise kopf.PermanentError("[EVENT] Owner reference is missing from Deployment!")
    elif parent not in event_register:
        if event['type'] == 'DELETED':
            logger.debug(f"[EVENT] Deployment's owner[{parent}] has been already deleted!")
            return
        raise kopf.TemporaryError(f"[EVENT] Deployment's owner[{parent}] is missing from index!", delay=3)
    ###
    progressing = next((con['status'] for con in event['object']['status'].get('conditions', [])
                        if con['type'] == 'Progressing'), None)
    available = next((con['status'] for con in event['object']['status'].get('conditions', [])
                      if con['type'] == 'Available'), None)
    ready = int(event['object']['status'].get('readyReplicas', 0))
    logger.info(f"[EVENT] Deployment {event['type']} - {progressing=}, {available=}, {ready=}")
    if (notifier := next(iter(event_register[parent]), None)) is None:
        return  # Skip due to unintended state
    else:
        notifier: WorkerNotifier
    if all(map(str2bool, (progressing, available))):
        if (prior := memo.get('ready', 0)) == ready:
            return  # No state change, skip notification
        elif bool(prior) < bool(ready):
            logger.info("[EVENT] Deployment is ready! Notify daemon..")
        elif bool(prior) > bool(ready):
            logger.warning("[EVENT] Deployment is unavailable! Notify daemon..")
        memo.ready = ready
        notifier.readiness.set()


@kopf.on.event('batch', 'v1', 'jobs', field="status", value=kopf.PRESENT,
               labels={"ptxedgeworkers.dataspace.ptx.org/type": "managed"},
               id="watcher/jobs")
async def jobs_watcher(event: kopf.RawEvent,
                       event_register: kopf.Index[str, WorkerNotifier],
                       logger: kopf.Logger,
                       **_: typing.Any) -> None:
    if event['type'] == 'ADDED':
        logger.debug(f"[EVENT] Jobs event: {event['type']} detected!")
        return  # Skip initial state
    # noinspection typed-dict
    parent: str | None = next((owner.get('name') for owner in event['object']["metadata"].get('ownerReferences', [])
                               if owner.get('kind') == PEW.kind), None)
    if parent is None:
        raise kopf.PermanentError("[EVENT] Owner reference is missing from Job!")
    elif parent not in event_register:
        if event['type'] == 'DELETED':
            logger.debug(f"[EVENT] Job's owner[{parent}] has been already deleted!")
            return
        raise kopf.TemporaryError(f"[EVENT] Jobs's owner[{parent}] is missing from index!", delay=3)
    ###
    active = int(event['object']['status'].get('active', 0))
    ready = int(event['object']['status'].get('ready', 0))
    succeeded = int(event['object']['status'].get('succeeded', 0))
    failed = int(event['object']['status'].get('failed', 0))
    logger.info(f"[EVENT] Job {event['type']} - {active=}, {ready=}, {succeeded=}, {failed=}")
    if (notifier := next(iter(event_register[parent]), None)) is None:
        return  # Skip due to unintended state
    else:
        notifier: WorkerNotifier
    if active and ready:
        logger.info("[EVENT] Job is ready! Notify daemon...")
        notifier.readiness.set()
    elif not (active or ready):
        if bool(succeeded):
            logger.info("[EVENT] Job is completed successfully! Notify daemon...")
            notifier.succeeded.set()
        elif bool(failed):
            logger.info("[EVENT] Job is failed! Notify daemon...")
            notifier.failed.set()
        else:
            logger.info("[EVENT] Job is inactive! Notify daemon...")
            notifier.readiness.set()


@kopf.on.event('', 'v1', 'pods', field="status.phase",
               value=lambda _phase, **_: _phase in ('Succeeded', 'Failed'),
               labels={"ptxedgeworkers.dataspace.ptx.org/type": "managed"},
               id="watcher/pods")
async def pods_watcher(event: kopf.RawEvent,
                       memo: kopf.Memo,
                       event_register: kopf.Index[str, WorkerNotifier],
                       logger: kopf.Logger,
                       **_: typing.Any) -> None:
    phase = event['object']['status']['phase']
    parent = event['object']['metadata'].get('labels', {}).get('ptxedgeworkers.dataspace.ptx.org/id')
    if parent is None:
        logger.warning(f"Parent reference is missing from pod labels! Fallback to extract from ownerReference!")
        # noinspection typed-dict
        parent = next((owner.get('name')
                       for owner in event['object']["metadata"].get('ownerReferences', [])
                       if owner.get('kind') in ('Job', 'ReplicaSet')), None)
    if parent is None:
        raise kopf.PermanentError("[EVENT] Owner reference is missing from pod!")
    elif parent not in event_register:
        if event['type'] == 'DELETED':
            logger.debug(f"[EVENT] Pod's owner[{parent}] has been already deleted!")
            return
        raise kopf.TemporaryError(f"[EVENT] Pod's owner[{parent}] is missing from index!", delay=3)
    ###
    logger.info(f"[EVENT] Pod {event['type']} - {phase=!s}")
    if (notifier := next(iter(event_register[parent]), None)) is None:
        return  # Skip due to unintended state
    else:
        notifier: WorkerNotifier
    if not memo.get('terminated', False):
        logger.info(f"[EVENT] Pod is terminated with status: {phase}! Notify daemon...")
        try:
            results = [
                {
                    'phase': phase,
                    'name': status.get('name'),
                    'finished': status.get('state', {}).get('terminated', {}).get('finishedAt'),
                    'code': status.get('state', {}).get('terminated', {}).get('exitCode'),
                    'reason': status.get('state', {}).get('terminated', {}).get('reason'),
                    'message': status.get('state', {}).get('terminated', {}).get('message')
                }
                for status in event['object']['status'].get('containerStatuses', [])
            ]
            logger.debug(f"[EVENT] Pod results:\n{pprint.pformat(results, indent=2)}")
            notifier.results.put_nowait(results)
            memo.terminated = True
        except asyncio.QueueFull | asyncio.QueueShutDown:
            logger.error(f"Failed to notify pod results! Skipping...")
    else:
        logger.debug(f"[EVENT] Pod result has been already collected!")


@kopf.on.event('networking.k8s.io', 'v1', 'ingresses', field="status", value=kopf.PRESENT,
               labels={"ptxedgeworkers.dataspace.ptx.org/type": "managed"},
               id="watcher/ingresses")
async def ingress_watcher(event: kopf.RawEvent,
                          memo: kopf.Memo,
                          event_register: kopf.Index[str, WorkerNotifier],
                          logger: kopf.Logger,
                          **_: typing.Any) -> None:
    ingress = event['object']['status'].get('loadBalancer', {}).get('ingress', [])
    logger.info(f"[EVENT] Ingress event: {event['type']} - {ingress=}")
    # noinspection typed-dict
    parent: str | None = next((owner.get('name') for owner in event['object']["metadata"].get('ownerReferences', [])
                               if owner.get('kind') == PEW.kind), None)
    if parent is None:
        raise kopf.PermanentError("[EVENT] Owner reference is missing from Ingress!")
    elif parent not in event_register:
        if event['type'] == 'DELETED':
            logger.debug(f"[EVENT] Ingress' owner[{parent}] has been already deleted!")
            return
        raise kopf.TemporaryError(f"[EVENT] Ingress' owner[{parent}] is missing from index!", delay=3)
    if ingress:
        if (prior := len(memo.get('ingress', []))) == (ips := len(ingress)):
            return  # No state change, skip notification
        elif bool(prior) < bool(ips):
            logger.info("[EVENT] Worker is exposed!")
        elif bool(prior) > bool(ips):
            logger.warning("[EVENT] Ingress is unavailable!")
        memo.ingress = ingress
        if (notifier := next(iter(event_register[parent]), None)) is not None:
            logger.debug("[EVENT] Notify daemon...")
            notifier: WorkerNotifier
            notifier.exposed.set()
