"""Inspect the MicroK8s image cache on master. Never touch volumes or the registry."""

import re
import subprocess
import sys
from collections import defaultdict

TAG = re.compile(r"(linnex\.cr\.cloud\.ru/agent-lab(?:-gpu|-router)?):[0-9a-f]{7}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def candidates(images: dict[str, str], created: dict[str, str], used: set[str], keep: int) -> list[str]:
    if not used or keep < 1:
        raise ValueError("Missing workload inventory or invalid retention")
    repos: dict[str, list[str]] = defaultdict(list)
    by_digest: dict[str, list[str]] = defaultdict(list)
    for ref, digest in images.items():
        by_digest[digest].append(ref)
        if match := TAG.fullmatch(ref):
            repos[match[1]].append(ref)
    protected = {images.get(ref, ref) for ref in used}
    for tags in repos.values():
        latest = sorted(tags, key=created.__getitem__, reverse=True)[:keep]
        protected.update(images[tag] for tag in latest)
    remove: list[str] = []
    for digest, refs in by_digest.items():
        tags = [ref for ref in refs if TAG.fullmatch(ref)]
        if not tags or digest in protected or not DIGEST.fullmatch(digest):
            continue
        aliases = {tag.split(":")[0] + "@" + digest for tag in tags}
        if any(ref not in tags and ref not in aliases and not DIGEST.fullmatch(ref) for ref in refs):
            continue
        # Delete tags last. An interrupted run must still be able to identify the release.
        remove.extend(sorted(ref for ref in refs if ref not in tags))
        remove.extend(sorted(tags))
    return remove


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True, timeout=90)


def inventory() -> dict[str, str]:
    lines = output("microk8s.ctr", "images", "ls").splitlines()
    if lines[0].split()[:3] != ["REF", "TYPE", "DIGEST"]:
        raise RuntimeError("Unexpected containerd inventory")
    return {row[0]: row[2] for row in map(str.split, lines[1:]) if row}


def workload_refs() -> set[str]:
    refs = set(output(
        "microk8s.kubectl", "get", "pods,deployments,statefulsets,daemonsets,cronjobs,jobs", "-A",
        "-o", 'jsonpath={..image}{" "}{..imageID}',
    ).split())
    if not any(TAG.fullmatch(ref) for ref in refs):
        raise RuntimeError("No active release found")
    lines = output("microk8s.ctr", "containers", "ls").splitlines()
    refs.update(row.split()[1] for row in lines[1:] if row.strip())
    return refs


def main(keep: int, apply: bool) -> None:
    images = inventory()
    created: dict[str, str] = {}
    for ref in images:
        if TAG.fullmatch(ref):
            details = output("microk8s.ctr", "images", "inspect", ref)
            when = re.search(r"Created: (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d+)?) \+0000 UTC", details)
            if not when:
                raise RuntimeError(f"Unknown creation time for {ref}")
            created[ref] = when[1]
    remove = candidates(images, created, workload_refs(), keep)
    for ref in sorted(created, key=created.__getitem__):
        print("remove" if ref in remove else "keep", ref, created[ref], images[ref])
    print("References selected:", len(remove), "apply:", apply, flush=True)
    if apply and remove:
        if inventory() != images or candidates(images, created, workload_refs(), keep) != remove:
            raise RuntimeError("Cache or workload inventory changed during inspection")
        _ = subprocess.run(["microk8s.ctr", "images", "rm", "--sync", *remove], check=True)
        if set(remove).intersection(inventory()):
            raise RuntimeError("Selected images still present")
    print(output("df", "-h", "/"))


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2] == "1")
