"""I4: immagini di pod e ScaledJob del namespace. Stdin: `kubectl get pods,scaledjobs -o json`; secondo argomento
facoltativo: `kubectl get nodes -o json` (dimensioni). Stampa CSV; `python3 images.py --selftest`."""
import csv
import json
import sys

REGISTRY = "harbor.neurogirder.internal/"


def judge(ref):
    """(registro interno, fissata per digest, tag latest)."""
    name, _, digest = ref.partition("@")
    last = name.rsplit("/", 1)[-1]
    tag = last.partition(":")[2]
    return ref.startswith(REGISTRY), bool(digest), not digest and tag in ("", "latest")


def containers(doc):
    for obj in doc["items"]:
        spec = obj["spec"]
        if obj["kind"] == "ScaledJob":
            spec = spec["jobTargetRef"]["template"]["spec"]
        for c in [*spec.get("initContainers", []), *spec["containers"]]:
            yield c["image"]


def main():
    refs = sorted(set(containers(json.load(sys.stdin))))
    sizes = {}
    if len(sys.argv) > 1:
        with open(sys.argv[1]) as f:
            for node in json.load(f)["items"]:
                for image in node["status"].get("images", []):
                    for name in image["names"]:
                        sizes[name] = image["sizeBytes"]
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["image", "internal_registry", "by_digest", "latest", "node_bytes"])
    for ref in refs:
        out.writerow([ref, *map(int, judge(ref)), sizes.get(ref, "")])
    judged = [judge(r) for r in refs]
    print(f"# {len(refs)} images; external {sum(not j[0] for j in judged)}; not by digest "
          f"{sum(not j[1] for j in judged)}; latest {sum(j[2] for j in judged)}")


def selftest():
    assert judge("harbor.neurogirder.internal/n/a@sha256:ab") == (True, True, False)
    assert judge("docker.io/library/redis") == (False, False, True)
    assert judge("harbor.neurogirder.internal/n/redis:7") == (True, False, False)
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
