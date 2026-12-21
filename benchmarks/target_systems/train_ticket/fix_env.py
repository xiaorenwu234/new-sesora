#!/usr/bin/env python3
"""修复 train-ticket deployment 配置缺口（一次性运维脚本）。

根因：集群中的 deployment 被剥掉了原始清单的 envFrom，导致：
  1. NACOS_ADDRS 缺失 → 服务发现默认指向 default 命名空间（实际在 train-ticket）
  2. 各服务 DB env（<PREFIX>_MYSQL_*）缺失 → 回退到 docker-compose 风格的
     独立主机名 ts-xxx-mysql（UnknownHostException）

secret（ts-<middle>-mysql）提供通用键 MYSQL_HOST/PORT/USER/PASSWORD/DATABASE，
但应用读带前缀键（AUTH_MYSQL_HOST 等），故用 secretKeyRef 显式映射。
所有服务共享 tsdb-mysql-leader 的 ts 库（user=ts）。
"""
import json
import subprocess

NS = "train-ticket"
PREFIX_KEYS = ["HOST", "PORT", "USER", "PASSWORD", "DATABASE"]


def kubectl(*args):
    return subprocess.run(["kubectl", *args], capture_output=True, text=True)


def main():
    deps = json.loads(kubectl("get", "deploy", "-n", NS, "-o", "json").stdout)
    secrets = {s["metadata"]["name"] for s in
               json.loads(kubectl("get", "secret", "-n", NS, "-o", "json").stdout)["items"]}
    patched, skipped = [], []
    for d in deps["items"]:
        name = d["metadata"]["name"]
        if not name.startswith("ts-"):
            continue
        middle = name[len("ts-"):-len("-service")] if name.endswith("-service") else name[len("ts-"):]
        prefix = middle.upper().replace("-", "_")
        secret = f"ts-{middle}-mysql"
        env = []
        if secret in secrets:
            for k in PREFIX_KEYS:
                env.append({"name": f"{prefix}_MYSQL_{k}",
                            "valueFrom": {"secretKeyRef": {"name": secret, "key": f"MYSQL_{k}"}}})
        container = {
            "name": d["spec"]["template"]["spec"]["containers"][0]["name"],
            "envFrom": [{"configMapRef": {"name": "nacos"}}],
            "resources": {"limits": {"cpu": "500m", "memory": "1024Mi"},
                          "requests": {"cpu": "100m", "memory": "300Mi"}},
        }
        if env:  # 仅在有 DB env 时传 env，避免空列表误删 NODE_IP
            container["env"] = env
        patch = {"spec": {"template": {"spec": {"containers": [container]}}}}
        r = kubectl("patch", "deploy", name, "-n", NS, "--type=strategic", "-p", json.dumps(patch))
        if r.returncode == 0:
            patched.append(f"{name} (db={secret if secret in secrets else 'none'})")
        else:
            skipped.append(f"{name}: {r.stderr.strip()[:120]}")
    print(f"PATCHED {len(patched)}:")
    for p in patched:
        print("  ", p)
    if skipped:
        print(f"FAILED {len(skipped)}:")
        for s in skipped:
            print("  ", s)


if __name__ == "__main__":
    main()