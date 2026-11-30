# Copyright 2025 Janos Czentye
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
export PROJECT_ROOT=$(shell dirname $(realpath $(firstword $(MAKEFILE_LIST))))
export REGISTRY=registry.k3d.local
export REGISTRY_PORT=5000
export REGISTRY_USER=admin
export REGISTRY_SECRET=admin
export REGISTRY_CACHE_DIR=${HOME}/.cache/${REGISTRY}

K3D_REG := registry.k3d.localhost:5000
REG_CREDS := ${REGISTRY_USER}:${REGISTRY_SECRET}
CA_DIR := ${PROJECT_ROOT}/registry/.certs/ca

ASSETS := ${PROJECT_ROOT}/assets

COMPONENTS := registry scheduler builder controller rest-api
PTX_CORE := catalog contract consent
CONNECTOR := connector mongodb
SAMPLES := convnet gbc
EXTRA := "busybox:latest"

build ::
	for mod in ${COMPONENTS}; do ${MAKE} -C $${mod} build; done
	${MAKE} -C ptx build
	${MAKE} -C samples build-all
	docker images

rebuild :: | purge build

setup ::
	mkdir -p ${REGISTRY_CACHE_DIR}
	k3d cluster create --config=${ASSETS}/k3d-dev-cluster.yaml
	kubectl create namespace ptx-edge && kubectl config set-context --current --namespace ptx-edge
	kubectl create namespace ptx-sandbox
	for img in ${COMPONENTS}; do \
		IMG=$$(docker image ls -f reference="ptx-edge/$${img}*" --format='{{.Repository}}:{{.Tag}}' | sort | head -n1); \
		# LOCAL_IMG="localhost:5000/$${IMG}"; \
		# docker tag $${IMG} $${LOCAL_IMG} && docker push $${LOCAL_IMG} && docker rmi $${LOCAL_IMG}; \
		if [ -z "$${IMG}" ]; then echo "Missing image: $${img}" && exit 1; fi; \
		echo "$${IMG} --> ${K3D_REG}/$${IMG}"; \
		skopeo copy --dest-cert-dir=${CA_DIR} --dest-creds=${REG_CREDS} docker-daemon:$${IMG} docker://${K3D_REG}/$${IMG}; \
	done
	for img in ${PTX_CORE}; do \
		IMG=$$(docker image ls -f reference="ptx-sandbox/$${img}*" --format='{{.Repository}}:{{.Tag}}' | sort | head -n1); \
		if [ -z "$${IMG}" ]; then echo "Missing image: $${img}" && exit 1; fi; \
		echo "$${IMG} --> ${K3D_REG}/$${IMG}"; \
		skopeo copy --dest-cert-dir=${CA_DIR} --dest-creds=${REG_CREDS} docker-daemon:$${IMG} docker://${K3D_REG}/$${IMG}; \
	done
	for img in ${CONNECTOR}; do \
		IMG=$$(docker image ls -f reference="ptx/$${img}*" --format='{{.Repository}}:{{.Tag}}' | sort | head -n1); \
		if [ -z "$${IMG}" ]; then echo "Missing image: $${img}" && exit 1; fi; \
		echo "$${IMG} --> ${K3D_REG}/$${IMG}"; \
		skopeo copy --dest-cert-dir=${CA_DIR} --dest-creds=${REG_CREDS} docker-daemon:$${IMG} docker://${K3D_REG}/$${IMG}; \
	done
	for img in ${SAMPLES}; do \
		IMG=$$(docker image ls -f reference="samples/$${img}*" --format='{{.Repository}}:{{.Tag}}' | sort | head -n1); \
		if [ -z "$${IMG}" ]; then echo "Missing image: $${img}" && exit 1; fi; \
		echo "$${IMG} --> ${K3D_REG}/$${IMG}"; \
		skopeo copy --dest-cert-dir=${CA_DIR} --dest-creds=${REG_CREDS} docker-daemon:$${IMG} docker://${K3D_REG}/$${IMG}; \
	done
	for img in ${EXTRA}; do \
    	# docker pull $${img}; \
		# IMG=$$(docker image ls -f reference="$${img}*" --format='{{.Repository}}:{{.Tag}}'); \
		# LOCAL_IMG="localhost:5000/$${IMG}"; \
		# docker tag $${IMG} $${LOCAL_IMG} && docker push $${LOCAL_IMG} && docker rmi $${LOCAL_IMG}; \
		if [ -z "$${img}" ]; then echo "Missing image: $${img}" && exit 1; fi; \
		echo "$${img} --> ${K3D_REG}/$${img}"; \
		skopeo copy --dest-cert-dir=${CA_DIR} --dest-creds=${REG_CREDS} docker://$${img} docker://${K3D_REG}/$${img}; \
	done
	@echo
	kubectl create configmap registry-root-ca.crt --from-file=ca.crt=registry/.certs/ca/ca.crt
	@echo
	@echo ">>> Uploaded images:"
	curl -Sskf --cacert ${CA_DIR}/ca.crt -u ${REG_CREDS} -X GET https://${K3D_REG}/v2/_catalog | python3 -m json.tool
	@#${MAKE} -C ../src/ptx/ run-catalog
	@echo
	@echo ">>> Configured CoreDNS entries:"
	kubectl -n kube-system get configmaps coredns -o jsonpath='{.data.NodeHosts}'

status ::
	@k3d cluster list --no-headers | grep -q ^ # check for existing cluster
	@kubectl get nodes --ignore-not-found -o wide
	@echo
	@-kubectl -n ptx-sandbox get all --ignore-not-found -o wide
	@echo
	@-kubectl get all,endpointslices,secrets,configmaps,pv,pvc,ingress,ingressroutes.traefik.io,middlewares.traefik.io \
 			--ignore-not-found -o wide
	@echo
	@-kubectl events
	@echo
	@pgrep -fa "^kubectl.*port-forward.*8888:8080" || true

shell ::
	-@kubectl run --rm --grace-period=3 --restart=Never --image alpine:latest -ti "shell" --command -- sh

########################################################################################################################

run-catalog ::
	kubectl -n ptx-sandbox apply -f ${ASSETS}/ptx-sandbox-setup.yaml -l app=catalog
	kubectl -n ptx-sandbox wait --for="condition=Ready" --timeout=30s pod/catalog
	@echo
	@kubectl -n ptx-sandbox get all -o wide
	@echo
	@echo ">>> Catalog is exposed as 'catalog.ptx-sandbox.svc.cluster.local'"
	-kubectl run --rm --restart=Never --image busybox:latest -ti "check" --command -- \
								sh -c "nslookup catalog.ptx-sandbox.svc.cluster.local; \
								wget -T3 -qO- http://catalog.ptx-sandbox.svc.cluster.local:3002/__admin/health; echo"

run-pdc-pod :: run-catalog
	kubectl apply -f ${ASSETS}/ptx-pdc-pod.yaml
	kubectl wait --for="condition=Ready" --timeout=30s pod/pdc
	@echo "Waiting for PDC to set up..."
	( kubectl logs -f pod/pdc -c connector & ) | timeout 60 grep -m1 "Server running on"
	@echo
	@kubectl get all -o wide
	@echo
	@echo ">>> PDC is exposed as 'pdc.ptx-edge.svc.cluster.local'"
	-kubectl run --rm --restart=Never --image busybox:latest -ti "check" --command -- \
								sh -c "nslookup pdc.ptx-edge.svc.cluster.local; \
								 	   wget -T3 -qS http://pdc.ptx-edge.svc.cluster.local:3000/ >/dev/null; echo"
	@echo
	$(eval NODE_IP = `kubectl get pod -l app=pdc -o jsonpath='{.items[].status.hostIP}'`)
	@echo ">>> PDC is exposed on http://${NODE_IP}:30003/"
	@curl -Ssf "http://${NODE_IP}:30003/" | grep "href"

run-pdc-daemon-headless :: run-catalog
	kubectl apply -f ${ASSETS}/ptx-pdc-daemon_headless.yaml
	kubectl wait --for=jsonpath='.status.numberReady'=1 --timeout=30s daemonset/pdc
	@echo "Waiting for PDC to set up..."
	for pod in $$(kubectl get pods -l app=pdc -o jsonpath='{.items[*].metadata.name}'); do \
		( kubectl logs -f pods/$${pod} -c connector --prefix & ) | timeout 90 grep -m1 "Server running on"; \
	done
	@echo
	@kubectl get all -o wide
	@echo
	@echo ">>> PDC is exposed as 'pdc.ptx-edge.svc.cluster.local'"
	-kubectl run --rm --restart=Never --image busybox:latest -ti "check" --command -- \
								sh -c "nslookup pdc-zone-a.ptx-edge.svc.cluster.local; \
									   nslookup pdc-zone-b.ptx-edge.svc.cluster.local; \
								 	   wget -T3 -qS http://pdc-zone-a.ptx-edge.svc.cluster.local:30003/ >/dev/null; echo"
	@echo
	$(eval NODE_IP = `kubectl get pod -l app=pdc -o jsonpath='{.items[].status.hostIP}'`)
	@echo ">>> PDC is exposed on http://${NODE_IP}:30003/"
	@curl -Ssf "http://${NODE_IP}:30003/" | grep "href"
	@#kubectl exec -ti ds/pdc --container builder -- sh

run-pdc-daemon-cluster :: run-catalog
	kubectl apply -f ${ASSETS}/ptx-pdc-daemon_cluster.yaml
	kubectl apply -f ${ASSETS}/ptx-pdc-ingess.yaml
	kubectl wait --for=jsonpath='.status.numberReady'=1 --timeout=30s daemonset/pdc
	@echo "Waiting for PDC to set up..."
	for pod in $$(kubectl get pods -l app=pdc -o jsonpath='{.items[*].metadata.name}'); do \
		( kubectl logs -f pods/$${pod} -c connector --prefix & ) | timeout 90 grep -m1 "Server running on"; \
	done
	@echo
	@kubectl get all -o wide
	@echo
	@echo ">>> PDC is exposed as 'pdc.ptx-edge.svc.cluster.local'"
	-kubectl run --rm --restart=Never --image busybox:latest -ti "check" --command -- \
								sh -c "nslookup pdc-zone-a.ptx-edge.svc.cluster.local; \
									   nslookup pdc-zone-b.ptx-edge.svc.cluster.local; \
								 	   wget -T3 -qS http://pdc-zone-a.ptx-edge.svc.cluster.local:3000/ >/dev/null; echo"
	wget -T3 -O /dev/null -qS http://localhost:8888/ptx-edge/zone-a/pdc/
	wget -T3 -O /dev/null -qS http://localhost:8888/ptx-edge/zone-b/pdc/
	@curl -Ssf "http://localhost:8888/ptx-edge/zone-a/pdc/" | grep "href"

run-api ::
	kubectl apply -f ${ASSETS}/ptx-rest-api-pod.yaml
	kubectl wait --for="condition=Ready" --timeout=30s pod/rest-api
	@#( kubectl port-forward service/rest-api 8888:8080 & ) && sleep 3
	@echo
	@echo ">>> REST-API is exposed on http://localhost:8888/ptx-edge/api/v1/ui"
	@#sleep 3
	@#wget -T3 -qS -O- --user=admin --password=admin http://localhost:8888/ptx-edge/api/v1/ui >/dev/null
	@#curl -LSs -u admin:admin "http://localhost:8888/ptx-edge/api/v1/versions" | python3 -m json.tool
	@echo
	kubectl apply -n ptx-edge -f ${PROJECT_ROOT}/controller/crd/ptx-edge-worker.yaml
	sleep 3s
	kubectl wait --for="condition=established" --timeout=30s crd/ptxedgeworkers.dataspace.ptx.org
	kubectl get all,crd -o wide
	@echo
	-kubectl exec -ti pod/rest-api -- sh || true
	kubectl delete pods/rest-api --now --wait

run-builder ::
	envsubst <${ASSETS}/ptx-builder-pod.yaml '$${DH_TOKEN}' | kubectl apply -f=-
	kubectl wait --for="condition=PodReadyToStartContainers" --timeout=30s pod/builder
	@echo
	kubectl get all -o wide
	@echo
	-kubectl exec -ti pod/builder -c builder -- sh
	kubectl delete pods/builder --now --wait
	kubectl delete pods,secrets -l app=builder -l app=worker --now --wait

run-builder2 ::
	envsubst <${ASSETS}/ptx-builder-pod2.yaml '$${DH_TOKEN}' | kubectl apply -f=-
	kubectl wait --for="condition=PodReadyToStartContainers" --timeout=30s pod/builder2
	@echo
	kubectl get all -o wide
	@echo
	-kubectl exec -ti pod/builder2 -c builder -- sh
	kubectl delete pods/builder2 --now --wait
	kubectl delete pods,secrets -l app=builder2 -l app=worker --now --wait

run-scheduler ::
	kubectl apply -f ${ASSETS}/ptx-scheduler-pod.yaml
	kubectl wait --for="condition=Ready" --timeout=30s pod/scheduler
	@echo
	kubectl get all -o wide
	@echo
	-kubectl exec -ti pod/scheduler -- sh || true
	kubectl delete pods/scheduler --now --wait
	#kubectl delete pods -l app=worker

run-controller ::
	@#kubectl apply -f https://github.com/nolar/kopf/raw/main/peering.yaml
	@#kubectl apply -n ptx-edge -f ${PROJECT_ROOT}/controller/crd/	# override default namespace
	#
	#kubectl apply -n ptx-edge -f ${PROJECT_ROOT}/controller/crd/0_peering-crd.yaml
	#kubectl apply -n ptx-edge -f ${PROJECT_ROOT}/controller/crd/1_peering.yaml
	kubectl apply -n ptx-edge -f ${PROJECT_ROOT}/controller/crd/ptx-edge-worker.yaml
	sleep 3s
	kubectl wait --for="condition=established" --timeout=30s crd/ptxedgeworkers.dataspace.ptx.org
		#crd/kopfpeerings.kopf.dev crd/clusterkopfpeerings.kopf.dev
	kubectl apply -f ${ASSETS}/ptx-controller-pod.yaml
	kubectl wait --for="condition=Ready" --timeout=30s pod/controller
	@echo
	kubectl get all,crd -o wide
	@echo
	-kubectl exec -ti pod/controller -- sh || true
	kubectl delete pods/controller --now --wait
	#kubectl delete pods -l app=worker

add-test-worker ::
	-@kubectl delete -f controller/test/test_pew_httpd.yaml
	kubectl apply -f controller/test/test_pew_httpd.yaml

add-test-task ::
	-@kubectl delete -f controller/test/test_pew_task.yaml
	kubectl apply -f controller/test/test_pew_task.yaml

del-test-worker ::
	kubectl delete -f pew/test

########################################################################################################################

run-sample-convnet ::
	kubectl apply -f ${ASSETS}/ptx-samples-convnet-job.yaml
	kubectl wait --for='jsonpath={.status.phase}=Bound' --timeout=20s pvc/worker-pvc
	@echo
	kubectl get all,pv,pvc -o wide
	@echo
	@#kubectl logs -f --all-containers --prefix --ignore-errors -l app=consumer
	kubectl wait --for="condition=PodReadyToStartContainers" pods -l app=consumer
	kubectl logs -f --prefix job/consumer builder
	kubectl wait --for="condition=ContainersReady" pods -l app=consumer
	kubectl logs -f --prefix job/consumer worker

run-sample-gbc ::
	kubectl apply -f ${ASSETS}/ptx-samples-gbc-job.yaml
	kubectl wait --for='jsonpath={.status.phase}=Bound' --timeout=20s pvc/worker-pvc
	@echo
	kubectl get all,pv,pvc -o wide
	@echo
	@#kubectl logs -f --all-containers --prefix --ignore-errors -l app=consumer
	kubectl wait --for="condition=PodReadyToStartContainers" pods -l app=consumer
	kubectl logs -f --prefix job/consumer builder
	kubectl wait --for="condition=ContainersReady" pods -l app=consumer
	@#kubectl logs -f --prefix -l app=consumer
	kubectl logs -f --prefix job/consumer worker

########################################################################################################################

run-test-job ::
	kubectl apply -f ${ASSETS}/ptx-test-worker-job.yaml
	kubectl wait --for='jsonpath={.status.phase}=Bound' --timeout=30s pvc/worker-pvc
	@echo
	kubectl get all,pv,pvc -o wide
	@echo
	@# kubectl wait --for="condition=Complete" --timeout=30s job/consumer
	@# kubectl logs job/consumer builder && kubectl logs job/consumer worker
	kubectl wait --for="condition=PodReadyToStartContainers" --timeout=20s pods -l app=consumer
	kubectl logs -f --prefix job/consumer-test-job builder
	kubectl wait --for="condition=ContainersReady" --timeout=20s pods -l app=consumer
	kubectl logs -f --prefix job/consumer-test-job worker


registry-ca ::
	kubectl create configmap registry-root-ca.crt --from-file=ca.crt=registry/.certs/ca/ca.crt || true

run-test-img :: registry-ca
	kubectl apply -f ${ASSETS}/ptx-test-worker-img.yaml
	kubectl wait --for='jsonpath={.status.phase}=Bound' --timeout=30s pvc/worker-pvc
	@echo
	kubectl get all,pv,pvc,configmaps,secrets -o wide
	@echo
	@# kubectl wait --for="condition=Complete" --timeout=30s job/consumer
	@# kubectl logs job/consumer builder && kubectl logs job/consumer worker
	kubectl wait --for="condition=PodReadyToStartContainers" --timeout=20s pods -l app=consumer
	kubectl logs -f --prefix job/consumer-test-img builder
	kubectl wait --for="condition=ContainersReady" pods --timeout=20s -l app=consumer
	kubectl logs -f --prefix job/consumer-test-img worker

ifneq (,$(wildcard ./.creds/dockerhub.token))
    include ./.creds/dockerhub.token
    export
endif

run-test-secret ::
	envsubst <${ASSETS}/ptx-test-worker-secret.yaml '$${DH_TOKEN}' | kubectl apply -f=-
	kubectl wait --for='jsonpath={.status.phase}=Bound' --timeout=30s pvc/worker-pvc
	@echo
	kubectl get all,pv,pvc,configmaps,secrets -o wide
	@echo
	@# kubectl wait --for="condition=Complete" --timeout=30s job/consumer
	@# kubectl logs job/consumer builder && kubectl logs job/consumer worker
	kubectl wait --for="condition=PodReadyToStartContainers" --timeout=20s pods -l app=consumer
	kubectl logs -f --prefix job/consumer-test-secret builder
	kubectl wait --for="condition=ContainersReady" pods --timeout=20s -l app=consumer
	kubectl logs -f --prefix job/consumer-test-secret worker

run-test-pod ::
	kubectl delete -f "${ASSETS}/ptx-test-worker-pod.yaml" || true
	kubectl delete event --all || true
	kubectl apply -f "${ASSETS}/ptx-test-worker-pod.yaml"
	${MAKE} status
	kubectl wait --for="condition=ContainersReady" pod/test

########################################################################################################################

run :: | registry-ca run-pdc-daemon-cluster run-api run-scheduler

launch :: | rebuild setup run-pdc-pod run-builder

log-pdc ::
	-kubectl logs --prefix --ignore-errors -f pdc connector

log-catalog ::
	-kubectl -n ptx-sandbox logs --prefix --ignore-errors -f pods/catalog catalog-wiremock

########################################################################################################################

stop ::
	( pgrep -f "^kubectl.*port-forward.*8888:8080" ) | xargs -r kill
	kubectl delete namespace ptx-edge --ignore-not-found --now && kubectl create namespace ptx-edge
	kubectl delete namespace ptx-sandbox --ignore-not-found --now && kubectl create namespace ptx-sandbox
	skopeo delete --cert-dir=${CA_DIR} --creds=${REG_CREDS} docker://${K3D_REG}/myworker:latest || true
	kubectl delete events --all

THIS_FILE := $(lastword $(MAKEFILE_LIST))

clear-test ::
	-kubectl delete all,pv,pvc,secret -l env=test
	-kubectl delete events --all
	@#${MAKE} -f $(THIS_FILE) status
	@echo && ${MAKE} -s status || true


teardown ::
	-docker ps -aq -f name=ptx-catalog | xargs -r docker rm -f
	-k3d cluster delete dev

reset :: | teardown build setup

purge :: clear-test
	rm -rf ${PROJECT_ROOT}/.cache
	sudo rm -rf ${REGISTRY_CACHE_DIR}
	docker image ls -qf "reference=ptx/*" -f "reference=ptx-edge/*" \
					 -f "reference=ptx-sandbox/*" -f "reference=samples/*" | xargs -r docker rmi -f
	docker image prune -f

.DEFAULT_GOAL := setup