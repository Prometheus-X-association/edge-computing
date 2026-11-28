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
import http
import pprint
import typing

import asyncer
import kopf
import yaml
from kubernetes.aio import client

from model.ptxedgeworker import PEW, PEWStatusOperatorItem, PEWStatusOperatorItemHandler, PEWStatusOperatorItemState
from utils.helper import convert_k8s_api_error

########################################################################################################################

TEMPLATE_FACTORY = {
    PEWStatusOperatorItemHandler.CONFIG: "worker_configmap.yaml.jinja2",
    PEWStatusOperatorItemHandler.BUILDER: "builder_service.yaml.jinja2",
    PEWStatusOperatorItemHandler.SERVICE: "worker_service.yaml.jinja2",
    PEWStatusOperatorItemHandler.MIDDLEWARE: "worker_middleware.yaml.jinja2",
    PEWStatusOperatorItemHandler.INGRESS: "worker_ingress.yaml.jinja2",
    PEWStatusOperatorItemHandler.DEPLOYMENT: "worker_deployment.yaml.jinja2",
    PEWStatusOperatorItemHandler.JOB: "worker_job.yaml.jinja2"
}


async def render_template(_type: PEWStatusOperatorItemHandler,
                          pew: PEW, name: str,
                          namespace: str,
                          memo: kopf.Memo) -> dict[str, typing.Any]:
    template = await asyncer.asyncify(memo.TEMPLATES.get_template)(name=TEMPLATE_FACTORY[_type])
    manifest = await template.render_async(name=name, namespace=namespace, spec=pew.spec, cfg=memo.CONFIG)
    body = await asyncer.asyncify(yaml.safe_load)(stream=manifest)
    return body


def patch_handler_status(memo: kopf.Memo,
                         patch: kopf.Patch,
                         handler: PEWStatusOperatorItemHandler,
                         failed: bool = False) -> None:
    memo.setdefault("operator", [])
    state = PEWStatusOperatorItem(
        handler=handler,
        state=PEWStatusOperatorItemState.FAILED if failed else PEWStatusOperatorItemState.FINISHED)
    if (existing_idx := next((i for i, o in enumerate(memo.operator)
                              if o.handler == handler), None)) is not None:
        memo.operator[existing_idx] = state
    else:
        memo.operator.append(state)
    patch.status['operator'] = [s.model_dump(mode="json") for s in memo.operator]


########################################################################################################################

async def create_worker_configuration(pew: PEW,
                                      *,
                                      name: str,
                                      namespace: str,
                                      memo: kopf.Memo,
                                      patch: kopf.Patch,
                                      logger: kopf.Logger,
                                      **_: typing.Any) -> None:
    logger.debug("-" * 100)
    logger.info("Rendering worker configuration manifest...")
    body = await render_template(PEWStatusOperatorItemHandler.CONFIG,
                                 pew=pew,
                                 name=name,
                                 namespace=namespace,
                                 memo=memo)
    kopf.adopt(body, strict=True, forced=True, nested="spec.template")
    logger.debug(f"Rendered configuration object:\n{pprint.pformat(body, indent=2, sort_dicts=False)}")
    ####
    try:
        async with client.ApiClient() as api_client:
            api = client.CoreV1Api(api_client=api_client)
            logger.info(f"Invoke k8s {api.__class__.__name__}...")
            # noinspection unresolved-references
            resp = await api.create_namespaced_config_map_with_http_info(
                namespace=namespace,
                body=client.V1ConfigMap(**body),
                field_manager=memo.CONFIG.controller.manager
            )
            status = http.HTTPStatus(resp.status_code)
            logger.debug(f"Received response: HTTP/{status} - {status.name}")
            if not status.is_success:
                patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.CONFIG, failed=True)
                raise kopf.TemporaryError(f"Kube API response: {status}")
            logger.info(f"Created resource: {resp.data.kind}/{resp.data.metadata.name}")
    except client.ApiException as ex:
        logger.error(convert_k8s_api_error(ex))
        patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.CONFIG, failed=True)
        raise kopf.TemporaryError(str(ex)) from ex
    ###
    patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.CONFIG)
    ###
    logger.debug("-" * 100)


async def create_worker_deployment(pew: PEW,
                                   *,
                                   name: str,
                                   namespace: str,
                                   memo: kopf.Memo,
                                   patch: kopf.Patch,
                                   logger: kopf.Logger,
                                   **_: typing.Any) -> None:
    logger.debug("-" * 100)
    logger.info("Rendering worker deployment manifest...")
    body = await render_template(PEWStatusOperatorItemHandler.DEPLOYMENT,
                                 pew=pew,
                                 name=name,
                                 namespace=namespace,
                                 memo=memo)
    kopf.adopt(body, strict=True, forced=True, nested="spec.template")
    logger.debug(f"Rendered deployment object:\n{pprint.pformat(body, indent=2, sort_dicts=False)}")
    ####
    try:
        async with client.ApiClient() as api_client:
            api = client.AppsV1Api(api_client=api_client)
            logger.info(f"Invoke k8s {api.__class__.__name__}...")
            # noinspection unresolved-references
            resp = await api.create_namespaced_deployment_with_http_info(
                namespace=namespace,
                body=client.V1Deployment(**body),
                field_manager=memo.CONFIG.controller.manager)
            status = http.HTTPStatus(resp.status_code)
            logger.debug(f"Received response: HTTP/{status} - {status.name}")
            if not status.is_success:
                patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.DEPLOYMENT,
                                     failed=True)
                raise kopf.TemporaryError(f"Kube API response: {status}")
            logger.info(f"Created resource: {resp.data.kind}/{resp.data.metadata.name}")
    except client.ApiException as ex:
        logger.error(convert_k8s_api_error(ex))
        patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.DEPLOYMENT, failed=True)
        raise kopf.TemporaryError(str(ex)) from ex
    ###
    patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.DEPLOYMENT)
    ###
    logger.debug("-" * 100)


async def create_worker_job(pew: PEW,
                            *,
                            name: str,
                            namespace: str,
                            memo: kopf.Memo,
                            patch: kopf.Patch,
                            logger: kopf.Logger,
                            **_: typing.Any) -> None:
    logger.debug("-" * 100)
    logger.info("Rendering worker job manifest...")
    body = await render_template(PEWStatusOperatorItemHandler.JOB,
                                 pew=pew,
                                 name=name,
                                 namespace=namespace,
                                 memo=memo)
    kopf.adopt(body, strict=True, forced=True, nested="spec.template")
    logger.debug(f"Rendered job object:\n{pprint.pformat(body, indent=2, sort_dicts=False)}")
    ####
    try:
        async with client.ApiClient() as api_client:
            api = client.BatchV1Api(api_client=api_client)
            logger.info(f"Invoke k8s {api.__class__.__name__}...")
            # noinspection unresolved-references
            resp = await api.create_namespaced_job_with_http_info(
                namespace=namespace,
                body=client.V1Job(**body),
                field_manager=memo.CONFIG.controller.manager)
            status = http.HTTPStatus(resp.status_code)
            logger.debug(f"Received response: HTTP/{status} - {status.name}")
            if not status.is_success:
                patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.JOB, failed=True)
                raise kopf.TemporaryError(f"Kube API response: {status}")
            logger.info(f"Created resource: {resp.data.kind}/{resp.data.metadata.name}")
    except client.ApiException as ex:
        logger.error(convert_k8s_api_error(ex))
        patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.JOB, failed=True)
        raise kopf.TemporaryError(str(ex)) from ex
    ###
    patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.JOB)
    ###
    logger.debug("-" * 100)


async def _create_service(pew: PEW,
                          _type: PEWStatusOperatorItemHandler,
                          *,
                          name: str,
                          namespace: str,
                          memo: kopf.Memo,
                          patch: kopf.Patch,
                          logger: kopf.Logger,
                          forced_name: bool = True) -> None:
    body = await render_template(_type,
                                 pew=pew,
                                 name=name,
                                 namespace=namespace,
                                 memo=memo)
    kopf.adopt(body, strict=True, forced=forced_name)
    logger.debug(f"Rendered service object:\n{pprint.pformat(body, indent=2, sort_dicts=False)}")
    ####
    try:
        async with client.ApiClient() as api_client:
            api = client.CoreV1Api(api_client=api_client)
            logger.info(f"Invoke k8s {api.__class__.__name__}...")
            # noinspection unresolved-references
            resp = await api.create_namespaced_service_with_http_info(
                namespace=namespace,
                body=client.V1Service(**body),
                field_manager=memo.CONFIG.controller.manager)
            status = http.HTTPStatus(resp.status_code)
            logger.debug(f"Received response: HTTP/{status} - {status.name}")
            if not status.is_success:
                patch_handler_status(memo=memo, patch=patch, handler=_type, failed=True)
                raise kopf.TemporaryError(f"Kube API response: {status}")
            logger.info(f"Created resource: {resp.data.kind}/{resp.data.metadata.name}")
    except client.ApiException as ex:
        logger.error(convert_k8s_api_error(ex))
        patch_handler_status(memo=memo, patch=patch, handler=_type, failed=True)
        raise kopf.TemporaryError(str(ex)) from ex


async def create_builder_service(pew: PEW,
                                 *,
                                 name: str,
                                 namespace: str,
                                 memo: kopf.Memo,
                                 patch: kopf.Patch,
                                 logger: kopf.Logger,
                                 **_: typing.Any) -> None:
    logger.debug("-" * 100)
    logger.info("Rendering builder webhook manifest...")
    await _create_service(pew,
                          PEWStatusOperatorItemHandler.BUILDER,
                          forced_name=False,
                          name=name,
                          namespace=namespace,
                          memo=memo,
                          patch=patch,
                          logger=logger)
    ###
    patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.BUILDER)
    logger.debug("-" * 100)


async def create_worker_service(pew: PEW,
                                *,
                                name: str,
                                namespace: str,
                                memo: kopf.Memo,
                                patch: kopf.Patch,
                                logger: kopf.Logger,
                                **_: typing.Any) -> None:
    logger.debug("-" * 100)
    logger.info("Rendering worker service manifest...")
    await _create_service(pew,
                          PEWStatusOperatorItemHandler.SERVICE,
                          forced_name=True,
                          name=name,
                          namespace=namespace,
                          patch=patch,
                          memo=memo,
                          logger=logger)
    ###
    patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.SERVICE)
    ###
    logger.debug("-" * 100)


async def create_middleware(pew: PEW,
                            *,
                            name: str,
                            namespace: str,
                            memo: kopf.Memo,
                            patch: kopf.Patch,
                            logger: kopf.Logger,
                            **_: typing.Any) -> None:
    logger.debug("-" * 100)
    logger.info("Rendering middleware manifest...")
    body = await render_template(PEWStatusOperatorItemHandler.MIDDLEWARE,
                                 pew=pew,
                                 name=name,
                                 namespace=namespace,
                                 memo=memo)
    kopf.adopt(body, strict=True, forced=False)
    logger.debug(f"Rendered middleware object:\n{pprint.pformat(body, indent=2, sort_dicts=False)}")
    ####
    try:
        async with client.ApiClient() as api_client:
            api = client.CustomObjectsApi(api_client=api_client)
            logger.info(f"Invoke k8s {api.__class__.__name__}...")
            # noinspection unresolved-references
            resp = await api.create_namespaced_custom_object_with_http_info(
                group="traefik.io",
                version="v1alpha1",
                namespace=namespace,
                plural="middlewares",
                body=body,
                field_manager=memo.CONFIG.controller.manager)
            status = http.HTTPStatus(resp.status_code)
            logger.debug(f"Received response: HTTP/{status} - {status.name}")
            if not status.is_success:
                patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.MIDDLEWARE,
                                     failed=True)
                raise kopf.TemporaryError(f"Kube API response: {status}")
            # noinspection unresolved-references
            logger.info(f"Created resource: {resp.data.get('kind')}/{resp.data.get('metadata', {}).get('name')}")
    except client.ApiException as ex:
        logger.error(convert_k8s_api_error(ex))
        patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.MIDDLEWARE, failed=True)
        raise kopf.TemporaryError(str(ex)) from ex
    ###
    patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.MIDDLEWARE)
    ###
    logger.debug("-" * 100)


async def create_ingress(pew: PEW,
                         *,
                         name: str,
                         namespace: str,
                         memo: kopf.Memo,
                         patch: kopf.Patch,
                         logger: kopf.Logger,
                         **_: typing.Any) -> None:
    logger.debug("-" * 100)
    logger.info("Rendering ingress manifest...")
    body = await render_template(PEWStatusOperatorItemHandler.INGRESS,
                                 pew=pew,
                                 name=name,
                                 namespace=namespace,
                                 memo=memo)
    kopf.adopt(body, strict=True, forced=False)
    logger.debug(f"Rendered ingress object:\n{pprint.pformat(body, indent=2, sort_dicts=False)}")
    ####
    try:
        async with client.ApiClient() as api_client:
            api = client.NetworkingV1Api(api_client=api_client)
            logger.info(f"Invoke k8s {api.__class__.__name__}...")
            # noinspection unresolved-references
            resp = await api.create_namespaced_ingress_with_http_info(
                namespace=namespace,
                body=client.V1Ingress(**body),
                field_manager=memo.CONFIG.controller.manager)
            status = http.HTTPStatus(resp.status_code)
            logger.debug(f"Received response: HTTP/{status} - {status.name}")
            if not status.is_success:
                patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.INGRESS, failed=True)
                raise kopf.TemporaryError(f"Kube API response: {status}")
            logger.info(f"Created resource: {resp.data.kind}/{resp.data.metadata.name}")
    except client.ApiException as ex:
        logger.error(convert_k8s_api_error(ex))
        patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.INGRESS, failed=True)
        raise kopf.TemporaryError(ex.reason) from ex
    ###
    patch_handler_status(memo=memo, patch=patch, handler=PEWStatusOperatorItemHandler.INGRESS)
    ###
    logger.debug("-" * 100)


########################################################################################################################

RESOURCE_FACTORY = {
    PEWStatusOperatorItemHandler.CONFIG: create_worker_configuration,
    PEWStatusOperatorItemHandler.BUILDER: create_builder_service,
    PEWStatusOperatorItemHandler.SERVICE: create_worker_service,
    PEWStatusOperatorItemHandler.MIDDLEWARE: create_middleware,
    PEWStatusOperatorItemHandler.INGRESS: create_ingress,
    PEWStatusOperatorItemHandler.DEPLOYMENT: create_worker_deployment,
    PEWStatusOperatorItemHandler.JOB: create_worker_job,
}


def load_and_create(_type: PEWStatusOperatorItemHandler) -> typing.Callable:
    return RESOURCE_FACTORY[_type]
