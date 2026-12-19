"""Read versioned interface and authorization snapshots declared in the system profile."""
from __future__ import annotations

from pathlib import Path

import yaml

from common.models import Evidence

INPUTS = {
    "interface_compatibility": ("baseline", "candidate"),
    "interface_permissions": ("expected", "effective"),
}


def collect(cfg, profile):
    records, errors = [], []
    declared = profile.get("interface_checks") or {}
    if not isinstance(declared, dict):
        return [], ["interface_checks must be a mapping of services to interfaces"]
    services = profile.get("service_mapping") or {}
    for service, interfaces in declared.items():
        if service not in services:
            errors.append(f"interface_checks: unknown service {service}")
            continue
        if not isinstance(interfaces, dict):
            errors.append(f"{service}: interfaces must be a mapping")
            continue
        for interface, checks in interfaces.items():
            if not isinstance(interface, str) or not interface.strip() or not isinstance(checks, dict):
                errors.append(f"{service}: expected a named interface with a mapping of checks")
                continue
            unknown = checks.keys() - INPUTS.keys()
            if unknown:
                errors.append(f"{service}/{interface}: unknown checks {', '.join(sorted(map(str, unknown)))}")
            for kind, sides in INPUTS.items():
                if kind not in checks:
                    continue
                settings = checks[kind]
                records.append(Evidence(
                    kind, "source", service,
                    {"interface": interface, "side": "scope", "document": {"inputs": list(sides)}},
                    source="system_profile", method="declared interface scope",
                    location="profile.interface_checks", system_id=cfg.system_id))
                if not isinstance(settings, dict):
                    errors.append(f"{service}/{interface} {kind}: settings must be a mapping")
                    continue
                for side in sides:
                    try:
                        value = settings.get(side)
                        if not isinstance(value, str) or not value.strip():
                            raise ValueError("snapshot path is missing")
                        path = Path(cfg.source.repo_path) / value
                        document = yaml.safe_load(path.read_text(encoding="utf-8"))
                        if not isinstance(document, dict):
                            raise ValueError("snapshot must be a mapping")
                    except (OSError, ValueError, yaml.YAMLError) as error:
                        errors.append(f"{service}/{interface} {side}: {error}")
                        continue
                    records.append(Evidence(
                        kind, "source", service,
                        {"interface": interface, "side": side, "document": document},
                        source="interface_snapshot", method=f"{side} snapshot",
                        location=str(path), system_id=cfg.system_id,
                        version=str(document.get("version", ""))))
    return records, errors
