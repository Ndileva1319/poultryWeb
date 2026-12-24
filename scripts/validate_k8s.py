#!/usr/bin/env python3
"""Validate the Kubernetes manifests against the project's best-practice rules.

    python scripts/validate_k8s.py                 # parses every YAML file under k8s/
    kustomize build k8s/overlays/prod | python scripts/validate_k8s.py -   # rendered output

Requires PyYAML (pip install pyyaml)."""
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
errors, docs = [], []


def err(obj, msg):
    errors.append(f"{obj.get('kind')}/{obj.get('metadata', {}).get('name')}: {msg}")


def load():
    if sys.argv[1:] == ["-"]:
        return [d for d in yaml.safe_load_all(sys.stdin) if d]
    out = []
    for path in sorted((ROOT / "k8s").rglob("*.yaml")):
        for d in yaml.safe_load_all(path.read_text()):
            if d and "kind" in d and d.get("kind") != "Kustomization":
                out.append(d)
            elif d is None:
                continue
    print(f"parsed {len(out)} Kubernetes objects from k8s/")
    return out


def check_container(obj, c, workload):
    sc = c.get("securityContext", {})
    name = c.get("name")
    if sc.get("allowPrivilegeEscalation") is not False:
        err(obj, f"{name}: allowPrivilegeEscalation must be false")
    if sc.get("readOnlyRootFilesystem") is not True:
        err(obj, f"{name}: readOnlyRootFilesystem must be true")
    if sc.get("capabilities", {}).get("drop") != ["ALL"]:
        err(obj, f"{name}: capabilities.drop must be [ALL]")
    if sc.get("runAsNonRoot") is not True:
        err(obj, f"{name}: runAsNonRoot must be true")
    res = c.get("resources", {})
    for kind in ("requests", "limits"):
        for r in ("cpu", "memory"):
            if r not in res.get(kind, {}):
                err(obj, f"{name}: missing resources.{kind}.{r}")
    if workload and c in obj["spec"]["template"]["spec"]["containers"]:
        for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
            if probe not in c:
                err(obj, f"{name}: missing {probe}")
        if obj["kind"] == "Deployment":
            if c.get("readinessProbe", {}).get("httpGet", {}).get("path") != "/readyz":
                err(obj, f"{name}: readinessProbe must hit /readyz")
            if c.get("livenessProbe", {}).get("httpGet", {}).get("path") != "/healthz":
                err(obj, f"{name}: livenessProbe must hit /healthz")
        if str(c.get("image", "")).endswith(":latest") and sys.argv[1:] == ["-"]:
            print(f"  note: {obj['metadata']['name']} uses a :latest image tag")


def main():
    global docs
    docs = load()
    kinds = {}
    for d in docs:
        kinds.setdefault(d["kind"], []).append(d)
    deployments = {d["metadata"]["name"]: d for d in kinds.get("Deployment", [])}

    for obj in kinds.get("Deployment", []) + kinds.get("StatefulSet", []):
        spec = obj["spec"]["template"]["spec"]
        psc = spec.get("securityContext", {})
        if psc.get("runAsNonRoot") is not True:
            err(obj, "pod runAsNonRoot must be true")
        if psc.get("seccompProfile", {}).get("type") != "RuntimeDefault":
            err(obj, "pod seccompProfile must be RuntimeDefault")
        if spec.get("automountServiceAccountToken") is not False:
            err(obj, "automountServiceAccountToken must be false")
        if not any(v.get("emptyDir") is not None for v in spec.get("volumes", [])):
            err(obj, "needs an emptyDir for /tmp (read-only root filesystem)")
        for c in spec.get("initContainers", []) + spec["containers"]:
            check_container(obj, c, True)
        if obj["kind"] == "Deployment":
            ru = obj["spec"].get("strategy", {}).get("rollingUpdate", {})
            if ru.get("maxUnavailable") != 0 or ru.get("maxSurge") != 1:
                err(obj, "rollingUpdate must be maxUnavailable: 0, maxSurge: 1")
            if spec.get("terminationGracePeriodSeconds") != 30:
                err(obj, "terminationGracePeriodSeconds must be 30")
            if not spec.get("topologySpreadConstraints"):
                err(obj, "missing topologySpreadConstraints")
            if "podAntiAffinity" not in spec.get("affinity", {}):
                err(obj, "missing podAntiAffinity")
        else:
            if not obj["spec"].get("volumeClaimTemplates"):
                err(obj, "StatefulSet needs volumeClaimTemplates")

    for kind, version in (("HorizontalPodAutoscaler", "autoscaling/v2"), ("PodDisruptionBudget", "policy/v1")):
        covered = set()
        for obj in kinds.get(kind, []):
            if obj["apiVersion"] != version:
                err(obj, f"apiVersion must be {version}")
            target = (obj["spec"].get("scaleTargetRef", {}).get("name")
                      or obj["spec"].get("selector", {}).get("matchLabels", {}).get("app.kubernetes.io/name"))
            covered.add(target)
        if deployments:
            missing = set(deployments) - covered
            if missing:
                errors.append(f"{kind} missing for: {sorted(missing)}")

    nps = kinds.get("NetworkPolicy", [])
    if not any(n["spec"].get("podSelector") == {} and set(n["spec"].get("policyTypes", [])) == {"Ingress", "Egress"}
               and not n["spec"].get("ingress") and not n["spec"].get("egress") for n in nps):
        errors.append("NetworkPolicy default-deny-all (ingress + egress) missing")
    if not any(any(p.get("port") == 53 for r in n["spec"].get("egress", []) for p in r.get("ports", [])) for n in nps):
        errors.append("NetworkPolicy DNS egress missing")

    ns = [n for n in kinds.get("Namespace", [])]
    for n in ns:
        if n["metadata"].get("labels", {}).get("pod-security.kubernetes.io/enforce") != "restricted":
            err(n, "namespace must enforce Pod Security 'restricted'")
    for s in kinds.get("Secret", []):
        for k, v in (s.get("stringData") or {}).items():
            if "<REPLACE" not in str(v):
                err(s, f"{k} looks like a real secret value - never commit secrets")
    for sa in kinds.get("ServiceAccount", []):
        if sa.get("automountServiceAccountToken") is not False:
            err(sa, "automountServiceAccountToken must be false")

    summary = ", ".join(f"{k}={len(v)}" for k, v in sorted(kinds.items()))
    print(f"objects: {summary}")
    if errors:
        print("\n".join("FAIL " + e for e in errors))
        sys.exit(1)
    print("K8S BEST-PRACTICE CHECKS PASSED")


if __name__ == "__main__":
    main()
