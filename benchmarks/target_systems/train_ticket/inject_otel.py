#!/usr/bin/env python3
"""为 train-ticket 41 个 Java ts-* 服务分批注入 OTel javaagent。

分发方式：ghcr/daocloud 镜像 blob 下载受阻，改为主机提取 javaagent.jar
（podman pull autoinstrumentation-java:2.34.0）后经 HTTP（192.168.1.248:8899）
分发，initContainer（busybox wget）拉入 emptyDir，JAVA_TOOL_OPTIONS 挂载。
OTLP gRPC → otel-collector.otel-demo-full（复用 full 可观测栈）。

先等 scale_up 完成（无 replicas=0 的 ts-*），再每批 BATCH 个滚动注入，
避免与拉起并发造成 CPU 饱和。幂等：已注入的服务跳过。
"""
import json
import subprocess
import time

NS = "train-ticket"
BATCH = 4
WAIT_S = 280
AGENT_URL = "http://192.168.1.248:8899/javaagent.jar"
INIT_IMAGE = "docker.m.daocloud.io/library/redis:alpine"  # 两节点均有缓存且含 wget；
# busybox/ghcr 镜像 blob 下载受 daocloud R2 后端故障影响不可拉取
OTLP = "http://otel-collector.otel-demo-full.svc.cluster.local:4317"
NON_JAVA = {"ts-avatar-service", "ts-voucher-service", "ts-ticket-office-service",
            "ts-news-service", "ts-ui-dashboard"}


def kc(*a):
    return subprocess.run(["kubectl", *a], capture_output=True, text=True)


def deploys():
    return json.loads(kc("get", "deploy", "-n", NS, "-o", "json").stdout)["items"]


def wait_scale_done():
    while True:
        zero = [d["metadata"]["name"] for d in deploys()
                if d["metadata"]["name"].startswith("ts-")
                and d["spec"]["replicas"] == 0]
        if not zero:
            return
        print(f"waiting scale_up: {len(zero)} still replicas=0", flush=True)
        time.sleep(30)


def injected(d):
    env = d["spec"]["template"]["spec"]["containers"][0].get("env", [])
    return any(e["name"] == "JAVA_TOOL_OPTIONS"
               and "javaagent" in (e.get("value") or "") for e in env)


def patch(d):
    name = d["metadata"]["name"]
    cname = d["spec"]["template"]["spec"]["containers"][0]["name"]
    wget = (f"i=0; until wget -q -O /otel-agent/javaagent.jar {AGENT_URL}; do "
            "i=$((i+1)); [ $i -ge 5 ] && exit 1; sleep 3; done; "
            "test -s /otel-agent/javaagent.jar")
    body = {"spec": {"template": {"spec": {
        "initContainers": [{
            "name": "otel-agent-init", "image": INIT_IMAGE,
            "command": ["sh", "-c", wget],
            "volumeMounts": [{"name": "otel-agent", "mountPath": "/otel-agent"}],
        }],
        "volumes": [{"name": "otel-agent", "emptyDir": {}}],
        "containers": [{
            "name": cname,
            "volumeMounts": [{"name": "otel-agent", "mountPath": "/otel-agent"}],
            "env": [
                {"name": "JAVA_TOOL_OPTIONS",
                 "value": "-javaagent:/otel-agent/javaagent.jar"},
                {"name": "OTEL_SERVICE_NAME", "value": name},
                {"name": "OTEL_EXPORTER_OTLP_ENDPOINT", "value": OTLP},
                {"name": "OTEL_EXPORTER_OTLP_PROTOCOL", "value": "grpc"},
                {"name": "OTEL_TRACES_EXPORTER", "value": "otlp"},
                {"name": "OTEL_METRICS_EXPORTER", "value": "otlp"},
                {"name": "OTEL_LOGS_EXPORTER", "value": "none"},
                {"name": "OTEL_METRIC_EXPORT_INTERVAL", "value": "15000"},
                {"name": "OTEL_RESOURCE_ATTRIBUTES",
                 "value": f"k8s.namespace.name={NS},k8s.deployment.name={name}"},
            ],
        }],
    }}}}
    r = kc("patch", "deploy", name, "-n", NS, "--type=strategic",
           "-p", json.dumps(body))
    return r.returncode == 0, r.stderr.strip()


def rollout_done(names):
    by = {d["metadata"]["name"]: d for d in deploys()}
    for n in names:
        st = by[n]["status"]
        if not (st.get("updatedReplicas", 0) >= 1
                and st.get("readyReplicas", 0) >= 1
                and st.get("replicas", 0) == 1):
            return False
    return True


def main():
    wait_scale_done()
    todo = sorted(d["metadata"]["name"] for d in deploys()
                  if d["metadata"]["name"].startswith("ts-")
                  and d["metadata"]["name"] not in NON_JAVA
                  and not injected(d))
    print(f"injecting {len(todo)} java services", flush=True)
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        print(f"\n=== batch {i//BATCH+1}: {', '.join(batch)}", flush=True)
        for s in batch:
            d = next(x for x in deploys() if x["metadata"]["name"] == s)
            ok, err = patch(d)
            if not ok:
                print(f"  PATCH FAIL {s}: {err}", flush=True)
        t0 = time.time()
        while time.time() - t0 < WAIT_S:
            time.sleep(15)
            if rollout_done(batch):
                break
        done = rollout_done(batch)
        print(f"  rollout {'OK' if done else 'TIMEOUT'}", flush=True)
        if not done:
            for s in batch:
                pods = json.loads(kc("get", "pods", "-n", NS, "-l",
                                     f"app={s}", "-o", "json").stdout)
                for p in pods["items"]:
                    for c in p["status"].get("containerStatuses", []):
                        w = c.get("state", {}).get("waiting")
                        if w:
                            print(f"   {p['metadata']['name']}: "
                                  f"{w.get('reason')}", flush=True)
    print("\n=== injection pass complete ===", flush=True)


if __name__ == "__main__":
    main()