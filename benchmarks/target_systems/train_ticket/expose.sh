#!/usr/bin/env bash
# train-ticket 评估入口暴露 + live manifest 导出（幂等）。
# 入口已是 NodePort：ts-gateway-service 18888:30467（/api/v1/*）、
# ts-ui-dashboard 8080:32677；遥测复用 otel-demo-full 栈（31687/31091）。
# 建议在 inject_otel.py 完成后运行，使快照含 OTel 注入后的期望配置。
set -euo pipefail
export KUBECONFIG="${KUBECONFIG:-/home/xueht/new-sesora/kubeconfig}"
NS=train-ticket
HERE="$(cd "$(dirname "$0")" && pwd)"
MDIR="$HERE/manifests"
mkdir -p "$MDIR"

# 1. NodePort 已存在（gateway 30467 / ui 32677），无需新增 Service
kubectl get svc ts-gateway-service ts-ui-dashboard -n "$NS" \
  -o custom-columns='NAME:.metadata.name,TYPE:.spec.type,NODEPORT:.spec.ports[*].nodePort'

# 2. Export live manifests (DESIRED_CONFIG snapshot)
for d in $(kubectl get deploy -n "$NS" -o name); do
  n="${d#deployment.apps/}"
  kubectl get "$d" -n "$NS" -o yaml > "$MDIR/deployment-$n.yaml"
done
for s in $(kubectl get svc -n "$NS" -o name); do
  n="${s#service/}"
  kubectl get "$s" -n "$NS" -o yaml > "$MDIR/service-$n.yaml"
done
for d in $(kubectl get ds -n "$NS" -o name 2>/dev/null); do
  n="${d#daemonset.apps/}"
  kubectl get "$d" -n "$NS" -o yaml > "$MDIR/daemonset-$n.yaml"
done
for s in $(kubectl get sts -n "$NS" -o name 2>/dev/null); do
  n="${s#statefulset.apps/}"
  kubectl get "$s" -n "$NS" -o yaml > "$MDIR/statefulset-$n.yaml"
done

echo "exposed: gateway 30467 / ui 32677"
echo "manifests exported: $MDIR ($(ls "$MDIR" | wc -l) files)"
