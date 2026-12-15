# policies/combo.rego
# ============================================================
# Static-Combo 跨资源 Rego 策略（conftest --combine 输入模式）
#
# 本策略只产出**通用静态规则 ID**（rule_id + domain），不出现任何 CNAA 契约术语。
# 是否把某 rule_id 解释成契约、是否允许 PASS→COMPLIANT，交 CNAA 侧映射层决定。
#
# 输入结构（由 scombo/manifest_index.py::dump_combine 产出，--combine 包装为 {contents,path}）：
#   input = [{
#     "contents": {
#       "workloads": [
#         {
#           "metadata": {"name", "namespace", "labels"},
#           "kind": "Deployment|StatefulSet|DaemonSet",
#           "role": "main|init|sidecar",
#           "replicas": int|null,
#           "spec": {"strategy", "terminationGracePeriodSeconds", "hasPreStopHook"},
#           "containers": [ ... ],
#           "volumes": [ ... ],
#           "hpa": bool, "pdb": bool, "source_file": str
#         }
#       ],
#       "hpas": [...], "pdbs": [...]
#     }
#   }]
#
# 输出 violation 结构（conftest 会把 msg 提到顶层，其余进 metadata）：
#   {"msg": str, "rule_id": str, "domain": str, "target": str, "severity": str, "check_id": str}
# ============================================================

package main

import rego.v1

# ── 通用：从 combine 输入提取 workload 列表 ──
workloads contains w if {
	some doc in input
	some w in doc.contents.workloads
}

workloads contains w if {
	not is_array(input)
	some w in input.workloads
}

# ============================================================
# single_replica_no_hpa：副本数 < 2 且无 HPA（仅 Deployment）
# ============================================================
violation contains v if {
	some w in workloads
	w.role == "main"
	w.kind == "Deployment"
	not w.hpa
	replicas := object.get(w.spec, "replicas", 1)
	replicas != null
	replicas < 2
	v := {
		"msg": sprintf("replicas=%v < 2 and no HPA targets %s", [replicas, w.metadata.name]),
		"rule_id": "single_replica_no_hpa",
		"domain": "scalability",
		"target": w.metadata.name,
		"severity": "medium",
		"check_id": "single_replica_no_hpa",
	}
}

# ============================================================
# hostpath_volume_mount：无状态 Deployment 挂载 hostPath 本地卷
# ============================================================
violation contains v if {
	some w in workloads
	w.role == "main"
	w.kind == "Deployment"   # 仅 Deployment 视为无状态
	some vol in w.volumes
	vol.hostPath
	v := {
		"msg": sprintf("Deployment %s mounts hostPath volume '%s' (local persistence on stateless workload)", [
			w.metadata.name,
			object.get(vol, "name", "unknown"),
		]),
		"rule_id": "hostpath_volume_mount",
		"domain": "scalability",
		"target": w.metadata.name,
		"severity": "medium",
		"check_id": "hostpath_volume_mount",
	}
}

# ============================================================
# missing_rolling_update_params：滚动更新策略缺 maxUnavailable/maxSurge
# ============================================================
violation contains v if {
	some w in workloads
	w.role == "main"
	w.kind == "Deployment"
	strategy := object.get(w.spec, "strategy", null)
	strategy != null
	object.get(strategy, "maxUnavailable", null) == null
	object.get(strategy, "maxSurge", null) == null
	v := {
		"msg": sprintf("Deployment %s rollingUpdate strategy lacks maxUnavailable/maxSurge", [w.metadata.name]),
		"rule_id": "missing_rolling_update_params",
		"domain": "deployability",
		"target": w.metadata.name,
		"severity": "low",
		"check_id": "missing_rolling_update_params",
	}
}

# ============================================================
# no_prestop_short_grace：无 preStop hook 且显式 terminationGracePeriodSeconds 过短（< 30s）
#   （已删除旧版 grace:=30 的永假死规则，仅保留对显式短 grace 的检查）
# ============================================================
violation contains v if {
	some w in workloads
	w.role == "main"
	grace := object.get(w.spec, "terminationGracePeriodSeconds", null)
	grace != null
	grace < 30
	not w.spec.hasPreStopHook
	v := {
		"msg": sprintf("Pod %s has no preStop hook and short grace period (%vs < 30s)", [
			w.metadata.name,
			grace,
		]),
		"rule_id": "no_prestop_short_grace",
		"domain": "deployability",
		"target": w.metadata.name,
		"severity": "medium",
		"check_id": "no_prestop_short_grace",
	}
}

# ============================================================
# missing_readiness_probe / missing_liveness_probe（跨资源补充视角，Polaris 已覆盖）
# ============================================================
violation contains v if {
	some w in workloads
	w.role == "main"
	some c in w.containers
	not c.readinessProbe
	v := {
		"msg": sprintf("container %s in %s has no readinessProbe", [
			object.get(c, "name", "unknown"),
			w.metadata.name,
		]),
		"rule_id": "missing_readiness_probe",
		"domain": "resilience",
		"target": w.metadata.name,
		"severity": "high",
		"check_id": "missing_readiness_probe",
	}
}

violation contains v if {
	some w in workloads
	w.role == "main"
	some c in w.containers
	not c.livenessProbe
	v := {
		"msg": sprintf("container %s in %s has no livenessProbe", [
			object.get(c, "name", "unknown"),
			w.metadata.name,
		]),
		"rule_id": "missing_liveness_probe",
		"domain": "resilience",
		"target": w.metadata.name,
		"severity": "medium",
		"check_id": "missing_liveness_probe",
	}
}

# ============================================================
# missing_pdb：无状态 Deployment 无 PodDisruptionBudget
# ============================================================
violation contains v if {
	some w in workloads
	w.role == "main"
	w.kind == "Deployment"
	not w.pdb
	v := {
		"msg": sprintf("Deployment %s has no PodDisruptionBudget", [w.metadata.name]),
		"rule_id": "missing_pdb",
		"domain": "resilience",
		"target": w.metadata.name,
		"severity": "low",
		"check_id": "missing_pdb",
	}
}

# ============================================================
# missing_resource_requests / missing_resource_limits：requests / limits 不完整
#   拆成两条独立规则，避免把 requests 缺失和 limits 缺失混为一谈
# ============================================================
violation contains v if {
	some w in workloads
	w.role == "main"
	some c in w.containers
	not has_requests_complete(c)
	v := {
		"msg": sprintf("container %s in %s has incomplete resources.requests", [
			object.get(c, "name", "unknown"),
			w.metadata.name,
		]),
		"rule_id": "missing_resource_requests",
		"domain": "scalability",
		"target": w.metadata.name,
		"severity": "medium",
		"check_id": "missing_resource_requests",
	}
}

violation contains v if {
	some w in workloads
	w.role == "main"
	some c in w.containers
	not has_limits_complete(c)
	v := {
		"msg": sprintf("container %s in %s has incomplete resources.limits", [
			object.get(c, "name", "unknown"),
			w.metadata.name,
		]),
		"rule_id": "missing_resource_limits",
		"domain": "scalability",
		"target": w.metadata.name,
		"severity": "medium",
		"check_id": "missing_resource_limits",
	}
}

has_requests_complete(c) if {
	res := object.get(c, "resources", {})
	req := object.get(res, "requests", {})
	req.cpu
	req.memory
}

has_limits_complete(c) if {
	res := object.get(c, "resources", {})
	lim := object.get(res, "limits", {})
	lim.cpu
	lim.memory
}
