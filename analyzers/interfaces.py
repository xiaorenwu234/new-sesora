"""Deterministic checks for declared interface snapshots."""
from __future__ import annotations

from analyzers.architecture import result


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _fields(fields):
    if not isinstance(fields, dict):
        raise ValueError("fields must be a mapping")
    for name, spec in fields.items():
        if (not _text(name) or not isinstance(spec, dict)
                or set(spec) != {"type", "required"}
                or not _text(spec["type"]) or type(spec["required"]) is not bool):
            raise ValueError("fields require a type and a boolean required flag")
    return fields


def _schema(snapshot):
    operations = snapshot.get("operations")
    if not _text(snapshot.get("version")) or not isinstance(operations, dict):
        raise ValueError("expected version and operations")
    for name, operation in operations.items():
        if not _text(name) or not isinstance(operation, dict) or set(operation) != {"inputs", "outputs", "errors"}:
            raise ValueError("operations require inputs, outputs and errors")
        _fields(operation["inputs"])
        _fields(operation["outputs"])
        errors = operation["errors"]
        if not isinstance(errors, list) or not all(map(_text, errors)):
            raise ValueError("errors must be a list of identifiers")
    return operations


def _compatibility(baseline, candidate):
    old, new = _schema(baseline), _schema(candidate)
    differences = []
    for name, before in sorted(old.items()):
        if name not in new:
            differences.append(f"removed operation {name}")
            continue
        after = new[name]
        for direction in ("inputs", "outputs"):
            first, second = before[direction], after[direction]
            for field in sorted(first.keys() - second.keys()):
                differences.append(f"{name} removed {direction} field {field}")
            for field in sorted(first.keys() & second.keys()):
                a, b = first[field], second[field]
                if a["type"] != b["type"]:
                    differences.append(f"{name} changed {direction} field {field} from {a['type']} to {b['type']}")
                if direction == "inputs" and not a["required"] and b["required"]:
                    differences.append(f"{name} made input {field} required")
                if direction == "outputs" and a["required"] and not b["required"]:
                    differences.append(f"{name} stopped guaranteeing output {field}")
        for field in sorted(after["inputs"].keys() - before["inputs"].keys()):
            if after["inputs"][field]["required"]:
                differences.append(f"{name} added required input {field}")
        for error in sorted(set(after["errors"]) - set(before["errors"])):
            differences.append(f"{name} introduced error {error}")
        for error in sorted(set(before["errors"]) - set(after["errors"])):
            differences.append(f"{name} removed documented error {error}")
    versions = f"{baseline['version']} → {candidate['version']}"
    return [f"{versions}: {item}" for item in differences], []


def _decisions(snapshot):
    cases = snapshot.get("decisions")
    if not isinstance(cases, list):
        raise ValueError("decisions must be a list")
    decisions = {}
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("decision must be a mapping")
        fields = tuple(case.get(key) for key in ("subject", "operation", "resource", "context"))
        decision = case.get("decision")
        if not all(map(_text, fields)) or decision not in ("allow", "deny"):
            raise ValueError("decision requires subject, operation, resource, context and allow or deny")
        if fields in decisions:
            raise ValueError(f"duplicate decision for {' / '.join(fields)}")
        decisions[fields] = decision
    return decisions


def _permissions(expected, effective):
    policy, observed = _decisions(expected), _decisions(effective)
    violations, gaps = [], []
    if not policy:
        gaps.append("expected policy has no declared cases")
    for case in sorted(policy.keys() | observed.keys()):
        label = " / ".join(case)
        if policy.get(case) == "deny" and observed.get(case) == "allow":
            violations.append(f"unexpected allow for {label}")
        elif case not in policy or case not in observed:
            gaps.append(f"missing {'expected' if case not in policy else 'effective'} decision for {label}")
    return violations, gaps


def _check(graph, contract, service, compare):
    kind, = contract.static_evidence
    evidence = graph.evidence(subject=service, kind=kind)
    interfaces = {}
    for ev in evidence:
        attrs = ev["attrs"]
        interfaces.setdefault(attrs["interface"], {})[attrs["side"]] = ev

    issues, signals, gaps = [], [], []
    for interface, snapshots in sorted(interfaces.items()):
        inputs = snapshots["scope"]["attrs"]["document"]["inputs"]
        missing = [side for side in inputs if side not in snapshots]
        if missing:
            gaps.append(f"{interface}: missing {', '.join(missing)} snapshot")
            continue
        inputs_ev = [snapshots[side] for side in inputs]
        automatic = any(ev["source"] == "llm_interface_source" for ev in inputs_ev)
        extraction_gaps = [gap for ev in inputs_ev for gap in ev["attrs"].get("gaps", [])]
        try:
            violations, unknown = compare(*(ev["attrs"]["document"] for ev in inputs_ev))
        except ValueError as error:
            gaps.append(f"{interface}: {error}")
        else:
            (signals if automatic else issues).extend(f"{interface}: {item}" for item in violations)
            gaps.extend(f"{interface}: {item}" for item in extraction_gaps + unknown)
            if automatic and not violations:
                gaps.append(f"{interface}: source extraction alone does not establish full coverage")

    verdict = result(evidence, issues or signals, signal=not issues, complete=not gaps)
    if signals or gaps:
        verdict["detail"] = " | ".join([*issues, *signals, *gaps])
    return verdict


def interface_compatibility(graph, contract, service):
    return _check(graph, contract, service, _compatibility)


def interface_permissions(graph, contract, service):
    return _check(graph, contract, service, _permissions)


CHECKS = {
    "interface_compatibility": interface_compatibility,
    "interface_permissions": interface_permissions,
}
