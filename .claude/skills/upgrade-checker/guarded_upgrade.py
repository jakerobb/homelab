#!/usr/bin/env python3
"""Upgrade Cilium, ArgoCD or the Matter server with a way back, for the upgrade-checker skill.

    guarded_upgrade.py prepare APP            # before merging: check it's healthy, save the way back
    guarded_upgrade.py ready APP              # exit 0 if prepared; renovate_prs.py asks before merging
    guarded_upgrade.py diff APP VERSION       # after merging (cilium, argocd): what a sync would change
    guarded_upgrade.py sync APP VERSION ID    # sync exactly the diff with that ID, check, roll back if bad
    guarded_upgrade.py status APP             # wait for that to finish: 0 ok, 1 not ok, 2 still running
    guarded_upgrade.py verify APP VERSION     # after merging (matter-server): are the devices back?

APP is cilium, argocd or matter-server. Run it on the Mac: `prepare` copies it to rpi5-1, and
everything happens there. rpi5-1 isn't part of the cluster and reaches the API server by a node's own
address, so it can still undo a Cilium upgrade that breaks pod networking. `sync` runs detached for
the same reason: it finishes, or rolls back, even if whoever started it loses their connection.

The rollback applies the manifests ArgoCD rendered for the old version, so it needs neither ArgoCD nor
the internet. The policy and the reasons are in argocd/README.md's Renovate section.

Needs only Python 3.9's standard library, and on rpi5-1 kubectl and argocd.
"""

import atexit
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve()
HOST = "jakerobb@rpi5-1.lan"
STATE_DIR = ".local/state/guarded-upgrade"  # under the home directory on rpi5-1
STATE = Path.home() / STATE_DIR
BACKUPS = Path.home() / "backups"

# How to put saved manifests back, matching how ArgoCD applies each app (argocd's Application sets
# ServerSideApply). Using ArgoCD's own field manager removes fields that only the new version had.
APPLY = {
    "cilium": ["--field-manager=argocd-controller"],
    "argocd": ["--field-manager=argocd-controller", "--server-side", "--force-conflicts"],
}
APPS = (*APPLY, "matter-server")
WORKLOADS = {"cilium": ("kube-system", ["ds/cilium", "ds/cilium-envoy", "deploy/cilium-operator"])}

PREPARED_FOR = 3 * 3600  # how long a `prepare` stays good
SETTLE = 5 * 60          # time to come up healthy before rolling back; Cilium normally takes about 90 seconds
RESTORE = 10 * 60        # time for a rollback to work; it keeps trying until then
SOAK = 2 * 60            # the checks must pass twice, this far apart
POLL = 15
WAIT = 8 * 60            # longest any one command blocks


class Failed(Exception):
    pass


def run(*cmd, timeout=60, ok=(0,), env=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})})
    except subprocess.TimeoutExpired:
        raise Failed(f"{' '.join(cmd[:4])} timed out after {timeout}s")
    if r.returncode not in ok:
        raise Failed(f"{' '.join(cmd[:4])} failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-600:]}")
    return r


def kubectl(*args, **kw):
    return run("kubectl", "--request-timeout=20s", *args, **kw)


def kubectl_json(*args):
    return json.loads(kubectl(*args, "-o", "json").stdout)


_kubeconfig = None


def argocd(*args, **kw):
    """`--core` skips the ArgoCD server, but looks for argocd-cm in the kubeconfig's current namespace."""
    global _kubeconfig
    if not _kubeconfig:
        fd, _kubeconfig = tempfile.mkstemp()  # created 0600
        atexit.register(os.unlink, _kubeconfig)
        os.write(fd, run("kubectl", "config", "view", "--flatten").stdout.encode())
        os.close(fd)
        run("kubectl", f"--kubeconfig={_kubeconfig}", "config", "set-context", "--current", "--namespace=argocd")
    return run("argocd", *args, "--core", env={"KUBECONFIG": _kubeconfig, "KUBECTL_EXTERNAL_DIFF": "diff -u"}, **kw)


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def path(app, name):
    return STATE / f"{app}.{name}"


def application(app):
    return kubectl_json("-n", "argocd", "get", "application", app)


def version(app):
    """The version the cluster has been told to run."""
    if app == "matter-server":
        d = kubectl_json("-n", app, "get", "deploy", app)
        image = next(c["image"] for c in d["spec"]["template"]["spec"]["containers"] if c["name"] == app)
        return image.split("@")[0].rsplit(":", 1)[1]
    return next(s["targetRevision"] for s in application(app)["spec"]["sources"] if "chart" in s)


def refresh(app):
    kubectl("-n", "argocd", "annotate", "application", app, "argocd.argoproj.io/refresh=normal", "--overwrite")


# --- checks: each returns a list of problems ---------------------------------------------------------

def rollout_problems(ns, names):
    out = []
    for name in names:
        try:
            kubectl("-n", ns, "rollout", "status", name, "--timeout=5s")
        except Failed as e:
            out.append(str(e))
    return out


def broken_apps():
    """Applications ArgoCD can't compare with Git, which is what a bad repo-server or controller looks like."""
    return sorted(a["metadata"]["name"] for a in kubectl_json("-n", "argocd", "get", "applications")["items"]
                  if a.get("status", {}).get("sync", {}).get("status") == "Unknown"
                  or any("Error" in c["type"] for c in a.get("status", {}).get("conditions", [])))


def cilium_problems(_):
    # Tests real traffic from outside the cluster: Cilium has twice reported healthy while it was broken.
    out = rollout_problems(*WORKLOADS["cilium"])
    if out:
        return out
    r = run("bash", str(STATE / "validate.sh"), timeout=240, ok=range(256), env={"ROLLOUT_TIMEOUT": "10s"})
    out = [x.strip() for x in r.stdout.splitlines() if x.strip().startswith("FAIL")]
    return out or ([] if r.returncode == 0 else [f"validate.sh exited {r.returncode}"])


def argocd_problems(before):
    items = kubectl("-n", "argocd", "get", "deploy,sts", "-o", "name").stdout.split()
    out = rollout_problems("argocd", items) if items else ["no workloads in the argocd namespace"]
    if out:
        return out
    try:
        with urllib.request.urlopen("https://argocd.jakerobb.org/healthz", timeout=10) as r:
            if r.status != 200:
                out.append(f"the web UI's health check returned {r.status}")
    except OSError as e:
        out.append(f"the web UI's health check failed: {e}")
    # Running isn't working: ask it to compare an app with Git, and see that it does.
    was = application("root")["status"].get("reconciledAt")
    refresh("root")
    end = time.time() + 90
    while application("root")["status"].get("reconciledAt") == was:
        if time.time() > end:
            return out + ["the controller didn't refresh the root app within 90s"]
        time.sleep(3)
    return out + [f"can't compare {a} with Git" for a in broken_apps() if a not in before.get("broken_apps", [])]


NODES_JS = """
const ws = new WebSocket("ws://localhost:5580/ws"); let first = true;
setTimeout(() => { console.error("no answer in 15s"); process.exit(1); }, 15000);
ws.onerror = () => { console.error("can't connect"); process.exit(1); };
ws.onmessage = e => {
  if (first) { first = false; ws.send(JSON.stringify({message_id: "1", command: "get_nodes"})); return; }
  const m = JSON.parse(e.data); if (m.message_id !== "1") return;
  console.log(JSON.stringify((m.result || []).map(n => (
    {id: n.node_id, name: n.attributes?.["0/40/3"] ?? "", available: n.available}))));
  process.exit(0);
};"""


def matter_nodes():
    return json.loads(kubectl("-n", "matter-server", "exec", "deploy/matter-server", "-c", "matter-server", "--",
                              "node", "-e", NODES_JS).stdout)


def matter_problems(before):
    out = rollout_problems("matter-server", ["deploy/matter-server"])
    if out:
        return out
    up = {n["id"] for n in matter_nodes() if n["available"]}
    return [f"{n['name']} (node {n['id']}) isn't connected" for n in before.get("nodes", [])
            if n["available"] and n["id"] not in up]


PROBLEMS = {"cilium": cilium_problems, "argocd": argocd_problems, "matter-server": matter_problems}


def problems(app, before):
    try:
        return PROBLEMS[app](before)
    except (Failed, OSError, KeyError, ValueError) as e:
        return [f"couldn't check: {e}"]


def sync_problems(app, target):
    """Did ArgoCD finish applying `target`? Leftovers it would prune don't count; it isn't asked to."""
    status = application(app)["status"]
    op = status.get("operationState", {})
    if target not in op.get("syncResult", {}).get("revisions", []) or op.get("phase") != "Succeeded":
        return [f"the sync to {target} hasn't succeeded ({op.get('phase')}: {op.get('message', '')[:300]})"]
    out = [f"{r['kind']}/{r['name']} is OutOfSync" for r in status.get("resources", [])
           if r.get("status") == "OutOfSync" and not r.get("requiresPruning")]
    return out if target in status["sync"].get("revisions", []) else ["ArgoCD hasn't compared the new version yet"]


def settle(check, budget):
    """Repeat `check` until it finds nothing wrong, or time runs out. Returns the last problems."""
    end = time.time() + budget
    while True:
        found = check()
        if not found or time.time() > end:
            return found
        log("not there yet: " + "; ".join(found)[:400])
        time.sleep(POLL)


# --- saved state -------------------------------------------------------------------------------------

def without_secrets(manifests):
    """ArgoCD blanks out Secrets when it prints manifests, so restoring those could wipe the real ones."""
    docs = [d.strip("\n") for d in re.split(r"(?m)^---\s*$", manifests) if d.strip()]
    return [d for d in docs if not re.search(r"(?m)^kind: Secret\s*$", d)]


def saved_differs(app, file):
    r = kubectl("diff", *APPLY[app], "-f", str(file), ok=(0, 1), timeout=120)
    return r.stdout if r.returncode else ""


def back_up_matter():
    """Copy the fabric (private keys included, so 0600) off the volume, and check the copy."""
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    file = BACKUPS / f"matter-server-data-pre-upgrade-{time.strftime('%Y%m%d-%H%M%S')}.tar"
    with open(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
        # .restored is left out because a restore has to create it last (see the init container).
        r = subprocess.run(["kubectl", "-n", "matter-server", "exec", "deploy/matter-server", "-c", "matter-server", "--",
                            "tar", "-C", "/data", "-cf", "-", "--exclude=lost+found", "--exclude=credentials",
                            "--exclude=./.restored", "."], stdout=f, stderr=subprocess.PIPE, timeout=120)
    try:
        if r.returncode:
            raise Failed(f"tar failed: {r.stderr.decode()[-300:]}")
        with tarfile.open(file) as t:
            files = {m.name.lstrip("./"): m for m in t.getmembers() if m.isfile()}
            for name, m in files.items():  # reads everything, so a cut-off archive fails here
                data = t.extractfile(m).read()
                if name.endswith(".json") and data:
                    json.loads(data)
        if not any(re.fullmatch(r"\d+\.json", n) for n in files) or not any(n.startswith("server-") for n in files):
            raise Failed("the backup is missing the fabric's files")
    except (Failed, tarfile.TarError, ValueError, EOFError) as e:
        file.unlink()
        raise Failed(f"the backup is no good: {e}")
    for old in sorted(BACKUPS.glob("matter-server-data-pre-upgrade-*.tar"))[:-5]:
        old.unlink()
    return str(file)


def lock(app):
    f = open(path(app, "lock"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def load_state(app):
    """The prepared state, if it can still be used; otherwise Failed says why not."""
    try:
        state = json.loads(path(app, "state").read_text())
    except (OSError, ValueError):
        raise Failed(f"{app} isn't prepared; run `prepare {app}`")
    if time.time() - state["at"] > PREPARED_FOR:
        raise Failed(f"{app} was prepared too long ago; run `prepare {app}` again")
    if path(app, "result").exists():
        raise Failed(f"that preparation has been used already; run `prepare {app}` again")
    return state


# --- commands ----------------------------------------------------------------------------------------

def cmd_prepare(app):
    held = lock(app)
    if not held:
        raise Failed(f"a sync of {app} is running")
    status = application(app)["status"]
    if (status["sync"]["status"], status["health"]["status"]) != ("Synced", "Healthy"):
        raise Failed(f"{app} is {status['sync']['status']}/{status['health']['status']}, not Synced/Healthy")
    state = {"app": app, "version": version(app), "at": time.time()}
    if app == "argocd":
        state["broken_apps"] = broken_apps()
    if app == "matter-server":
        state["nodes"] = matter_nodes()
        if not any(n["available"] for n in state["nodes"]):
            raise Failed("no Matter device is connected, so there'd be no telling whether the update broke anything")
    found = problems(app, state)
    if found:
        raise Failed(f"{app} isn't healthy to begin with: " + "; ".join(found))

    if app == "matter-server":
        state["backup"] = back_up_matter()
        what = f"backup in {state['backup']}, connected: " + ", ".join(n["name"] for n in state["nodes"] if n["available"])
    else:
        docs = without_secrets(argocd("app", "manifests", app, "--source", "git", timeout=120).stdout)
        if len(docs) < 20:
            raise Failed(f"only {len(docs)} manifests rendered for {app}; expected dozens")
        new = path(app, "saved.new.yaml")
        new.write_text("\n---\n".join(docs) + "\n")
        differs = saved_differs(app, new)
        if differs:
            raise Failed("the saved manifests don't match the cluster, so they wouldn't restore it:\n" + differs[:2000])
        new.replace(path(app, "saved.yaml"))  # only now: this may be the last good copy
        what = f"{len(docs)} manifests saved, and they match the cluster"
    path(app, "result").unlink(missing_ok=True)
    path(app, "state").write_text(json.dumps(state))
    print(f"prepared {app} {state['version']}: {what}")


def cmd_ready(app):
    state = load_state(app)
    if version(app) != state["version"]:
        raise Failed(f"{app} has moved from {state['version']} to {version(app)} since it was prepared")
    print(f"{app} is prepared")


def read_diff(app, target):
    """What a sync to `target` would change, and an ID for it that's the same each time it's computed."""
    refresh("root")
    end = time.time() + WAIT
    while target not in application(app)["status"]["sync"].get("revisions", []) or version(app) != target:
        if time.time() > end:
            raise Failed(f"{app} still isn't at {target} in ArgoCD; is it merged?")
        time.sleep(5)
    text = argocd("app", "diff", app, ok=(0, 1), timeout=180).stdout
    stable = "\n".join(x for x in text.splitlines() if not re.match(r"(--- |\+\+\+ |diff )", x))
    return text, hashlib.sha256(stable.encode()).hexdigest()[:12]


def cmd_diff(app, target):
    if app not in APPLY:
        raise Failed(f"{app} syncs by itself; use `verify`")
    text, diff_id = read_diff(app, target)
    print(text or "(no changes)")
    print(f"DIFF ID: {diff_id}")


def cmd_sync(app, target, diff_id):
    if app not in APPLY:
        raise Failed(f"{app} syncs by itself; use `verify`")
    held = lock(app)
    if not held:
        raise Failed(f"a sync of {app} is already running")
    load_state(app)
    if read_diff(app, target)[1] != diff_id:
        raise Failed("the diff has changed since you read it; run `diff` again")
    with open(path(app, "log"), "w") as out:
        # The worker inherits the lock, and its own session, so it outlives this connection.
        subprocess.Popen([sys.executable, str(HERE), "--here", "_work", app, target], stdin=subprocess.DEVNULL,
                         stdout=out, stderr=out, start_new_session=True, pass_fds=[held.fileno()])
    print(f"started syncing {app} to {target}; now run `status {app}`")


def roll_back(app, state):
    saved = path(app, "saved.yaml")
    try:
        argocd("app", "terminate-op", app)  # or a restarted controller would carry on with it
    except Failed as e:
        log(f"no sync to stop: {e}")

    def back():
        try:
            kubectl("apply", *APPLY[app], "-f", str(saved), timeout=180)
            if saved_differs(app, saved):
                return ["the cluster doesn't match the saved version"]
        except Failed as e:
            return [str(e)]
        return problems(app, state)

    return settle(back, RESTORE)


def work(app, target):
    state = json.loads(path(app, "state").read_text())
    log(f"syncing {app} from {state['version']} to {target}")

    def check():
        try:
            return sync_problems(app, target) or problems(app, state)
        except Failed as e:
            return [str(e)]

    try:
        # Not waiting for it, because ArgoCD restarts itself in the middle of its own upgrade.
        argocd("app", "sync", app, "--async")
    except Failed as e:
        log(f"the sync command failed: {e}")
    found = settle(check, SETTLE)
    if not found:
        log(f"all checks pass; checking again in {SOAK}s")
        time.sleep(SOAK)
        found = check() and settle(check, 60)  # a second look, so one dropped packet doesn't roll it back
    if not found:
        # Hooks are flagged for pruning too, but every sync recreates them, and they don't make the app OutOfSync.
        left = [f"{r['kind']}/{r['name']}" for r in application(app)["status"].get("resources", [])
                if r.get("requiresPruning") and not r.get("hook")]
        return {"result": "ok", "left_to_prune": left}
    log("ROLLING BACK: " + "; ".join(found))
    after = roll_back(app, state)
    return {"result": "rollback failed" if after else "rolled back", "why": found, "problems_now": after}


def cmd__work(app, target):
    try:
        result = work(app, target)
    except Exception as e:  # whatever happens, leave a verdict behind
        result = {"result": "crashed", "why": [repr(e)]}
    log(json.dumps(result))
    path(app, "result").write_text(json.dumps({"app": app, "to": target, **result}, indent=2))


def cmd_status(app):
    end = time.time() + WAIT
    while not path(app, "result").exists():
        held = lock(app)
        if held:  # nobody's working on it
            held.close()
            if path(app, "result").exists():
                break
            raise Failed(f"no sync of {app} is running, and none left a result; check {path(app, 'log')} and the cluster")
        if time.time() > end:
            print(path(app, "log").read_text()[-1500:] + "\nstill running")
            sys.exit(2)
        time.sleep(3)
    print(path(app, "log").read_text()[-3000:])
    print(path(app, "result").read_text())
    sys.exit(json.loads(path(app, "result").read_text())["result"] != "ok")


def cmd_verify(app, target):
    if app in APPLY:
        raise Failed(f"`sync` checks {app} itself")
    state = load_state(app)

    def check():
        if version(app) != target:
            return [f"the cluster is still on {version(app)}"]
        return problems(app, state)

    refresh(app)
    found = settle(check, WAIT - 60)
    if found:
        raise Failed(f"{app} {target}: " + "; ".join(found) + f"\nbackup from before: {state['backup']}")
    path(app, "result").write_text(json.dumps({"app": app, "to": target, "result": "ok"}))
    print(f"{app} is on {target}, and every device that was connected before is connected again")


COMMANDS = {"prepare": (cmd_prepare, 1), "ready": (cmd_ready, 1), "diff": (cmd_diff, 2), "sync": (cmd_sync, 3),
            "status": (cmd_status, 1), "verify": (cmd_verify, 2)}


def from_the_mac(args):
    if args[0] == "prepare":
        run("ssh", HOST, f"mkdir -p -m 700 {STATE_DIR}")
        run("scp", "-q", str(HERE), str(HERE.parents[3] / "talos/cilium/validate.sh"), f"{HOST}:{STATE_DIR}/")
    return subprocess.run(["ssh", HOST, "python3", f"{STATE_DIR}/{HERE.name}", "--here", *args]).returncode


def main(args):
    here = args[:1] == ["--here"]
    args = args[1:] if here else args
    commands = {**COMMANDS, "_work": (cmd__work, 2)} if here else COMMANDS
    if (not args or args[0] not in commands or len(args) != commands[args[0]][1] + 1 or args[1] not in APPS
            or not all(re.fullmatch(r"[\w.+-]+", a) for a in args)):
        sys.exit(__doc__)
    try:
        if not here:
            return from_the_mac(args)
        os.umask(0o077)
        commands[args[0]][0](*args[1:])
    except Failed as e:
        sys.exit(f"REFUSED: {e}" if args[0] in ("prepare", "ready", "sync") else str(e))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
