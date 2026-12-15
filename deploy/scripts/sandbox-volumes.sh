#!/usr/bin/env bash
# Постоянные каталоги узла Kata. Привязка только к локальным PVC Sandbox.
set -euo pipefail
namespace=${K8S_NAMESPACE:-platform}
node=${SANDBOX_NODE:-master}
kubectl get node "$node" -o name
volume() {
    local name=$1 capacity=$2
    cat <<YAML
---
apiVersion: v1
kind: PersistentVolume
metadata:
  name: ${namespace}-sandbox-$name
spec:
  storageClassName: ""
  persistentVolumeReclaimPolicy: Retain
  accessModes: [ReadWriteOnce]
  capacity:
    storage: $capacity
  local:
    path: /var/lib/linnex/$name
  claimRef:
    namespace: $namespace
    name: sandbox-$name
  nodeAffinity:
    required:
      nodeSelectorTerms:
        - matchExpressions:
            - key: kubernetes.io/hostname
              operator: In
              values: [$node]
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  namespace: $namespace
  name: sandbox-$name
spec:
  storageClassName: ""
  volumeName: ${namespace}-sandbox-$name
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: $capacity
YAML
}
{
    volume environments 4Gi
    volume programs 8Gi
} | kubectl apply -f -
kubectl -n "$namespace" wait --for=jsonpath='{.status.phase}'=Bound --timeout=90s \
    pvc/sandbox-environments pvc/sandbox-programs
