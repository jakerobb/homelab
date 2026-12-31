#!/usr/bin/env python3
"""Test the cluster after merging updates, for the upgrade-checker skill.

    check_apps.py baseline                  # before merging: record what's already wrong
    check_apps.py verify APP=VERSION ...    # after: are they deployed, and is anything newly wrong?

APP is an ArgoCD Application, or compose/SERVICE for a container on rpi5-1. VERSION is the image tag
or chart version that was merged.

`verify` waits up to 15 minutes for the versions to be running, then looks for anything wrong that
wasn't in the baseline, twice, 3 minutes apart: nodes, ArgoCD apps, pods, restarts, alerts, the
HTTPS probes of every hostname, metrics targets, and DNS lookups through both resolvers. It exits 0 if
all is well, 1 with the list if not, and 2 if it's still waiting (run it again; each run blocks for
at most 9 minutes).

Run it on the Mac. Needs only ssh to rpi5-1 and Python 3.9 (macOS's own).
"""

import json
import re
import shlex
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

HOST = "jakerobb@rpi5-1.lan"
STATE = Path.home() / ".local/state/upgrade-checker/baseline.json"
PROMETHEUS = "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1/query?query="
RESOLVERS = ("192.168.102.130", "192.168.102.2")
NAMES = ("gateway.lan", "example.com")
QUERIES = {
    "alert": 'ALERTS{alertstate="firing",alertname!~"Watchdog|InfoInhibitor"}',
    "probe": "probe_success == 0",
    "target": "up == 0",
}
DEPLOY = 15 * 60    # time for ArgoCD to notice a merge and roll it out
SOAK = 3 * 60       # a second look this much later catches crash loops and slow probes
POLL = 20
BLOCK = 9 * 60      # longest one run may take
BASELINE_FOR = 6 * 3600


def ssh(command):
    r = subprocess.run(["ssh", HOST, command], capture_output=True, text=True, timeout=90)
    if r.returncode:
        raise RuntimeError(f"`{command[:60]}` failed: {r.stderr.strip()[-300:]}")
    return r.stdout


def kube(what):
    return json.loads(ssh(f"kubectl get {what} -o json"))["items"]


def query(expression):
    raw = ssh("kubectl get --raw " + shlex.quote(PROMETHEUS + urllib.parse.quote(expression)))
    return json.loads(raw)["data"]["result"]


def workload(pod):
    """A name for the pod's workload that survives it being replaced."""
    owner = next(iter(pod["metadata"].get("ownerReferences", [])), None)
    name = pod["metadata"]["name"]
    if owner:
        name = re.sub(r"-[a-z0-9]{8,10}$", "", owner["name"]) if owner["kind"] == "ReplicaSet" else owner["name"]
    return f"{pod['metadata']['namespace']}/{name}"


def pod_problems(pods):
    """(problems, {container: restarts}). Finished pods and CI runners come and go, so they're skipped."""
    problems, restarts = set(), {}
    for p in pods:
        if p["status"].get("phase") == "Succeeded" or p["metadata"]["namespace"] == "arc-runners" \
                or any(o["kind"] == "Job" for o in p["metadata"].get("ownerReferences", [])):
            continue
        for c in p["status"].get("containerStatuses", []):
            restarts[f"{workload(p)}/{p['metadata']['uid']}/{c['name']}"] = c["restartCount"]
        ready = {c["type"]: c["status"] for c in p["status"].get("conditions", [])}.get("Ready")
        if ready != "True":
            problems.add(f"pod of {workload(p)} isn't ready")
    return problems, restarts


def describe(kind, metric):
    if kind == "alert":
        where = metric.get("namespace") or metric.get("instance") or ""
        return f"alert {metric['alertname']} is firing" + (f" ({where})" if where else "")
    if kind == "probe":
        return f"{metric.get('instance')} fails its probe"
    return f"no metrics from {metric.get('job')} ({metric.get('namespace') or metric.get('instance')})"


def look():
    """Everything that's wrong now, the restart counts, and what each app runs."""
    problems = set()
    for n in kube("nodes"):
        if {c["type"]: c["status"] for c in n["status"]["conditions"]}.get("Ready") != "True":
            problems.add(f"node {n['metadata']['name']} isn't ready")
    running = {}
    for a in kube("applications.argoproj.io -n argocd"):
        name, status, spec = a["metadata"]["name"], a.get("status", {}), a["spec"]
        sync, health = status.get("sync", {}), status.get("health", {}).get("status")
        if (sync.get("status"), health) != ("Synced", "Healthy"):
            problems.add(f"app {name} is {sync.get('status')}/{health}")
        images = [i.split("@")[0].rsplit(":", 1)[-1] for i in status.get("summary", {}).get("images", [])]
        charts = [s.get("targetRevision") for s in spec.get("sources", [spec.get("source", {})]) if "chart" in s]
        running[name] = images + charts
    found, restarts = pod_problems(kube("pods -A"))
    problems |= found
    for kind, expression in QUERIES.items():
        problems |= {describe(kind, r["metric"]) for r in query(expression)}
    lookups = "; ".join(f"echo {s} {n} $(dig +short +time=3 +tries=2 @{s} {n} | grep -c '^[0-9]')"
                        for s in RESOLVERS for n in NAMES)
    for line in ssh(lookups).splitlines():
        server, name, answers = line.split()
        if answers == "0":
            problems.add(f"{server} doesn't resolve {name}")
    for line in ssh("docker ps -a --format '{{.Names}} {{.Image}} {{.State}}'").splitlines():
        name, image, state = line.split()
        running[f"compose/{name}"] = [image.split("@")[0].rsplit(":", 1)[-1]]
        if state != "running":
            problems.add(f"compose/{name} is {state}")
    return problems, restarts, running


def not_deployed(wanted, running, problems):
    """Which of the merged versions aren't up yet."""
    out = []
    for app, version in wanted.items():
        if app not in running:
            sys.exit(f"no such app: {app}")
        if not any(v and v.lstrip("v") == version.lstrip("v") for v in running[app]):
            out.append(f"{app} isn't running {version} yet (it has {', '.join(sorted(set(filter(None, running[app]))))})")
        out += [p for p in problems if p.startswith(f"app {app} is ")]
    return out


def new_problems(before, problems, restarts):
    """What's wrong now and wasn't before. A new pod starts from 0 restarts, so any restart counts."""
    out = problems - set(before["problems"])
    for container, count in restarts.items():
        if count > before["restarts"].get(container, 0):
            name, uid, inner = container.rsplit("/", 2)
            out.add(f"{name} ({inner}) restarted {count - before['restarts'].get(container, 0)} time(s)")
    return sorted(out)


def cmd_baseline():
    problems, restarts, _ = look()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"at": time.time(), "problems": sorted(problems), "restarts": restarts}))
    print("baseline saved; already wrong: " + ("; ".join(sorted(problems)) or "nothing"))


def cmd_verify(*wanted):
    if not wanted or not all(re.fullmatch(r"[\w./-]+=[\w.+-]+", w) for w in wanted):
        sys.exit(__doc__)
    wanted = dict(w.split("=") for w in wanted)
    before = json.loads(STATE.read_text()) if STATE.exists() else {"at": 0}
    if time.time() - before["at"] > BASELINE_FOR:
        sys.exit("no recent baseline; run `baseline` before merging")
    started = before.setdefault("verifying", {}).setdefault(json.dumps(wanted, sort_keys=True), time.time())
    STATE.write_text(json.dumps(before))  # so a second run carries on from the first
    ssh("kubectl -n argocd annotate application root argocd.argoproj.io/refresh=normal --overwrite")
    blocked, clean_since, last = time.time() + BLOCK, None, ["nothing checked yet"]
    while time.time() < blocked:
        try:
            problems, restarts, running = look()
            last = not_deployed(wanted, running, problems)
            waiting = bool(last)
            last = last or new_problems(before, problems, restarts)
        except (RuntimeError, subprocess.TimeoutExpired, ValueError) as e:
            last, waiting = [f"couldn't check: {e}"], False
        if not last:
            clean_since = clean_since or time.time()
            if time.time() - clean_since >= SOAK:
                print("ok: " + ", ".join(f"{a} {v}" for a, v in wanted.items()) + "; nothing newly wrong")
                return
        else:
            clean_since = None
            if time.time() - started > DEPLOY:
                sys.exit("NOT OK:\n" + "\n".join(f"- {p}" for p in last))
            print(time.strftime("%H:%M:%S"), "waiting: " if waiting else "not right yet: ", "; ".join(last)[:300], flush=True)
        time.sleep(POLL)
    print("still checking; run it again")
    sys.exit(2)


if __name__ == "__main__":
    commands = {"baseline": cmd_baseline, "verify": cmd_verify}
    if len(sys.argv) < 2 or sys.argv[1] not in commands or (sys.argv[1] == "baseline" and len(sys.argv) > 2):
        sys.exit(__doc__)
    commands[sys.argv[1]](*sys.argv[2:])
