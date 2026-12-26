#!/usr/bin/env python3
"""The Proxmox maintenance window: upgrade the host, reboot it, and put everything back.

Rebooting Proxmox takes HexOS (the NAS) down, and with it every Kubernetes volume, so
everything that uses one is stopped first. Runs on the jump box (rpi5-1), which stays up
throughout. See docs/proxmox-maintenance-window.md.

  check       is maintenance due, and is it safe to start? Changes nothing on the cluster
              or the VMs (it does refresh Proxmox's package lists).
              Exit code 0 = go, 10 = not due, 20 = blocked
  start       run the window, detached, as the systemd unit `proxmox-maintenance`.
              Installs what the last `check` saw, and nothing else: if the pending
              packages have changed since, or there was no `check`, it doesn't start
  skip REASON email why a scheduled window isn't going ahead
  status      what the current or last run did
  resume      finish restoring after a run that was interrupted or gave up
  clear-hold  allow runs again after a failed one

It's detached on purpose: whatever started it (a Claude session, an SSH connection) can die
without leaving the cluster half shut down. Once it has changed anything, every way out goes
through restore(), which works from the actual state and the inventory taken at the start,
so it can be run again at any point.

Tests: python3 -m unittest discover -s scripts/proxmox-maintenance
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import fcntl
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
UNIT = "proxmox-maintenance"
STATE_DIR = HOME / ".local" / "state" / "proxmox-maintenance"
NAS_OUTAGE = str(HOME / "bin" / "nas-outage.sh")
ETCD_BACKUP = str(HOME / "bin" / "etcd-snapshot-backup.sh")
TALOSCONFIG = str(HOME / "talos" / "homelab" / "talosconfig")
CONTROL_PLANES = "192.168.102.11,192.168.102.12,192.168.102.13"
# The heartbeat's ping URL (a secret). No file, no heartbeat. See the docs page.
HC_SECRET = HOME / "bin" / "secrets" / "healthchecks-proxmox-maintenance.sops.yaml"
# Holds MAINTENANCE_MAIL_TO=<address>. Created by hand on the jump box; systemd reads it.
ENV_FILE = Path("/etc/default/proxmox-maintenance")
NTFY_URL = "https://ntfy.jakerobb.org/homelab-alerts"  # unauthenticated: no secrets in messages

WORKER = "talos-worker-1"  # the worker that lives on the Proxmox host
VMS = {"101": WORKER, "102": "hexos"}  # in shutdown order
NAS_HOST, NAS_PORTS = "truenas.lan", (3260, 2049)  # iSCSI, NFS
# nas-outage.sh moves these two to temporary storage, so nothing here may scale them down.
CARVED_OUT = ("restock-radar", "ntfy")
RUNNERS_NS = "arc-runners"
ARGO = ("sts", "argocd", "argocd-application-controller")

# Due when the last boot was this long ago. Windows start at about the same time every
# fourth Tuesday, so 28 would always be a few minutes short.
DUE_DAYS = 27
KERNEL_MIN_AGE_DAYS = 5
SCHEDULED_WEEKDAY = 1  # Tuesday
CHECK_WINDOW = (dt.time(4, 0), dt.time(4, 30))
START_WINDOW = (dt.time(4, 0), dt.time(5, 0))  # later, to leave time to review the packages

# Updates that only take effect when the host or its VMs restart.
NEEDS_RESTART = re.compile(r"^(proxmox-kernel-|pve-qemu-kvm$|pve-firmware$|amd64-microcode$)")
READONLY_VOLUME = re.compile(r"EXT4-fs.*(aborted journal|read-only)")

MINUTE = 60
HOUR = 60 * MINUTE


class Abort(Exception):
    """Something isn't right, and nothing has been changed yet."""


class Failure(Exception):
    """A command or a wait failed. After changes began, that means: restore."""


class System:
    """Everything that touches the outside world, so the tests can replace it."""

    def run(self, cmd, timeout=120):
        try:
            p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               errors="replace", timeout=timeout)
            return p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired:
            return 124, "", f"timed out after {timeout}s"
        except OSError as e:
            return 127, "", str(e)

    def port_open(self, host, port):
        try:
            socket.create_connection((host, port), timeout=5).close()
            return True
        except OSError:
            return False

    def mail_configured(self):
        return ENV_FILE.exists()

    def mail(self, subject, body):
        to = os.environ["MAINTENANCE_MAIL_TO"]
        subprocess.run(["/usr/sbin/sendmail", to], text=True, timeout=120, check=True,
                       input=f"To: {to}\nSubject: {subject}\n\n{body}\n")

    def ntfy(self, title, message, priority):
        req = urllib.request.Request(NTFY_URL, data=message.encode(), method="POST",
                                     headers={"Title": title, "Priority": str(priority)})
        urllib.request.urlopen(req, timeout=15).close()

    def ping(self, suffix):
        if not HC_SECRET.exists():
            return
        rc, url, _ = self.run(["sops", "--decrypt", "--extract", '["url"]', str(HC_SECRET)])
        if rc == 0 and url.strip():
            urllib.request.urlopen(url.strip() + suffix, timeout=15).close()

    def sleep(self, seconds):
        time.sleep(seconds)

    def monotonic(self):
        return time.monotonic()

    def now(self):
        return dt.datetime.now().astimezone()


class Maintenance:
    def __init__(self, system=None, state_dir=STATE_DIR, dry_run=False, force=False,
                 scheduled=False):
        self.sys = system or System()
        self.dir = Path(state_dir)
        self.dry_run, self.force, self.scheduled = dry_run, force, scheduled
        self.dir.mkdir(parents=True, exist_ok=True)
        # A dry run keeps its own state, so it can't be mistaken for a real run.
        self.state_file = self.dir / ("dry-run.json" if dry_run else "state.json")
        self.hold_file = self.dir / "HOLD"
        self.checked_file = self.dir / "checked.json"  # the packages the last `check` listed
        self.state = {}

    # --- plumbing -------------------------------------------------------------------

    def log(self, msg):
        line = f"{self.sys.now():%Y-%m-%d %H:%M:%S}  {msg}"
        print(line, file=sys.stderr, flush=True)
        with open(self.dir / "maintenance.log", "a") as f:
            f.write(line + "\n")

    def load(self):
        try:
            self.state = json.loads(self.state_file.read_text())
        except FileNotFoundError:
            self.state = {}
        return self.state

    def save(self, **changes):
        """Atomic, and called before the change it describes, so a crash can only leave
        us restoring something that didn't need it."""
        self.state.update(changes)
        self.write_json(self.state_file, self.state)

    @staticmethod
    def write_json(path, data):
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)

    def phase(self, name):
        self.log(f"== {name}")
        self.save(phase=name)

    def problem(self, msg):
        self.log(f"PROBLEM: {msg}")
        self.save(problems=self.state.get("problems", []) + [msg])

    def query(self, cmd, timeout=120, tries=3):
        """Runs a command and returns its stdout. Raises Failure if it keeps failing."""
        for attempt in range(tries):
            if attempt:
                self.sys.sleep(10)
            rc, out, err = self.sys.run(cmd, timeout)
            if rc == 0:
                return out
        raise Failure(f"`{shlex.join(cmd)[:200]}` failed ({rc}): {err.strip()[-300:]}")

    def change(self, cmd, timeout=120, tries=1):
        """A command that changes something. Only logged in a dry run."""
        self.log(("would run: " if self.dry_run else "run: ") + shlex.join(cmd))
        return "" if self.dry_run else self.query(cmd, timeout, tries)

    def kube(self, *args):
        return self.query(["kubectl", *args])

    def kube_json(self, *args):
        return json.loads(self.kube("get", *args, "-o", "json"))

    @staticmethod
    def on_proxmox(command):
        return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                "-o", "ServerAliveInterval=15", "proxmox", command]

    def pve(self, command, timeout=120, tries=3):
        return self.query(self.on_proxmox(command), timeout, tries)

    def wait(self, what, ready, timeout, every=10, nag=None):
        """Polls ready() until it's true. A Failure inside ready() counts as "not yet".
        nag = (seconds, message): alert once if it takes that long, and keep waiting."""
        if self.dry_run:
            self.log(f"would wait for: {what}")
            return
        self.log(f"waiting for: {what}")
        start = self.sys.monotonic()
        while True:
            try:
                if ready():
                    return
            except Failure:
                pass
            waited = self.sys.monotonic() - start
            if nag and waited > nag[0]:
                self.alert("Proxmox maintenance needs you", nag[1], push=5)
                nag = None
            if waited > timeout:
                raise Failure(f"gave up after {int(timeout / MINUTE)} min waiting for: {what}")
            self.sys.sleep(every)

    def alert(self, subject, body, push=None):
        """Email, plus a push at the given priority. Never raises: an alert that can't be
        sent mustn't stop a restore."""
        self.log(f"alert: {subject}: {body}")
        if self.dry_run:
            return
        sends = [lambda: self.sys.mail(subject, body)]
        if push:
            sends.append(lambda: self.sys.ntfy(subject, body.split("\n\n")[0], push))
        for send in sends:
            try:
                send()
            except Exception as e:
                self.log(f"couldn't send an alert: {type(e).__name__}")

    def ping(self, suffix=""):
        if self.dry_run:
            return
        try:
            self.sys.ping(suffix)
        except Exception as e:  # no details: they could hold the URL
            self.log(f"heartbeat ping failed: {type(e).__name__}")

    # --- looking at things ----------------------------------------------------------

    def in_window(self, window):
        now = self.sys.now()
        return now.weekday() == SCHEDULED_WEEKDAY and window[0] <= now.time() < window[1]

    def pending(self):
        """What a full-upgrade would do: ({package: new version}, [removed packages])."""
        out = self.pve("LC_ALL=C apt-get -s full-upgrade")
        inst = dict(re.findall(r"^Inst (\S+) (?:\[\S+\] )?\((\S+)", out, re.M))
        return inst, re.findall(r"^Remv (\S+)", out, re.M)

    def kernels(self):
        """(running, newest installed), e.g. 7.0.14-34-pve."""
        running, newest = self.pve(
            "uname -r; ls /boot/vmlinuz-* | sed s,/boot/vmlinuz-,, | sort -V | tail -1").split()
        return running, newest

    def boot_id(self):
        return self.pve("cat /proc/sys/kernel/random/boot_id", timeout=30, tries=1).strip()

    def uptime_days(self):
        return float(self.pve("cat /proc/uptime").split()[0]) / 86400

    def kernel_age_days(self, package):
        """Days since Proxmox published a pending kernel, from its repo's Last-Modified."""
        out = self.pve(
            f"url=$(apt-get --print-uris download {shlex.quote(package)} | cut -d\"'\" -f2) && "
            "curl -fsSIL --max-time 30 \"$url\"")
        dates = re.findall(r"^last-modified:\s*(.+?)\s*$", out, re.M | re.I)
        if not dates:
            raise Failure("no Last-Modified date")
        return (self.sys.now() - email.utils.parsedate_to_datetime(dates[-1])).total_seconds() / 86400

    def vm_running(self, vmid):
        return "running" in self.pve(f"qm status {vmid}", timeout=30)

    def pods_with_volumes(self):
        """Namespaces and names of the live pods that mount a PVC."""
        return [(p["metadata"]["namespace"], p["metadata"]["name"])
                for p in self.kube_json("pods", "-A")["items"]
                if p["status"].get("phase") not in ("Succeeded", "Failed")
                and any("persistentVolumeClaim" in v for v in p["spec"].get("volumes", []))]

    def volume_namespaces(self):
        """Namespaces whose workloads get stopped."""
        names = {p["metadata"]["namespace"] for p in self.kube_json("pvc", "-A")["items"]}
        return sorted(names - set(CARVED_OUT))

    def replicas(self, kind, ns, name):
        """None if it doesn't exist."""
        out = self.kube("-n", ns, "get", kind, name, "--ignore-not-found", "-o", "json")
        return json.loads(out)["spec"].get("replicas", 1) if out.strip() else None

    @staticmethod
    def node_ready(node):
        return any(c["type"] == "Ready" and c["status"] == "True" for c in node["status"]["conditions"])

    def unhealthy_apps(self):
        return sorted(a["metadata"]["name"]
                      for a in self.kube_json("applications", "-n", "argocd")["items"]
                      if a.get("status", {}).get("sync", {}).get("status") != "Synced"
                      or a.get("status", {}).get("health", {}).get("status") != "Healthy")

    def alerts(self):
        found = json.loads(self.kube(
            "get", "--raw",
            "/api/v1/namespaces/monitoring/services/alertmanager-operated:9093/proxy/api/v2/alerts"))
        return sorted({a["labels"]["alertname"] for a in found
                       if a["status"]["state"] == "active"
                       and a["labels"].get("severity") in ("warning", "critical")})

    def readonly_lines(self):
        """How many read-only-volume lines each surviving worker's kernel log has. The log
        goes back to boot, so only an increase means anything."""
        counts = {}
        for node in self.kube_json("nodes")["items"]:
            name = node["metadata"]["name"]
            if name == WORKER or "node-role.kubernetes.io/control-plane" in node["metadata"]["labels"]:
                continue
            ip = next(a["address"] for a in node["status"]["addresses"] if a["type"] == "InternalIP")
            out = self.query(["talosctl", "--talosconfig", TALOSCONFIG, "-e", CONTROL_PLANES,
                              "-n", ip, "dmesg"])
            counts[name] = len(READONLY_VOLUME.findall(out))
        return counts

    # --- check ----------------------------------------------------------------------

    def check(self, window=CHECK_WINDOW, refresh=True):
        """{"verdict": go | not-due | blocked, "reasons": [...], ...}"""
        info = {}

        def verdict(v, *reasons):
            return {"verdict": v, "reasons": list(reasons), **info}

        if self.scheduled and not self.in_window(window):
            return verdict("not-due", "outside the scheduled window (Tuesday, 4am)")
        if self.hold_file.exists():
            return verdict("blocked", f"on hold since a failed run: {self.hold_file.read_text().strip()}")
        if refresh and not self.dry_run:
            self.pve("apt-get -qq -o DPkg::Lock::Timeout=300 update", timeout=10 * MINUTE)

        updates, removals = self.pending()
        if refresh and not self.dry_run:
            self.write_json(self.checked_file, {"updates": updates, "removals": removals})
        running, newest = self.kernels()
        days = self.uptime_days()
        info.update(days_since_boot=round(days, 1), running_kernel=running,
                    newest_installed_kernel=newest, updates=updates, removals=removals)
        if not self.force:
            if days < DUE_DAYS:
                return verdict("not-due", f"Proxmox last booted {days:.0f} days ago (due after {DUE_DAYS})")
            wanted = self.pve("test -e /var/run/reboot-required && echo yes || true").strip()
            if not (any(NEEDS_RESTART.match(p) for p in updates) or running != newest or wanted):
                return verdict("not-due", "nothing pending needs a reboot")

        blocked = self.host_blockers(updates, removals) + self.cluster_blockers()
        return verdict("blocked", *blocked) if blocked else verdict("go")

    def host_blockers(self, updates, removals):
        out = []
        if not self.sys.mail_configured():
            out.append(f"no email recipient: {ENV_FILE} doesn't exist")
        if removals:
            out.append(f"the upgrade would remove packages: {', '.join(removals)}")
        for package in updates:
            if self.force or not re.match(r"proxmox-kernel-\d.*-signed$", package):
                continue
            try:
                age = self.kernel_age_days(package)
            except Failure as e:
                out.append(f"can't tell how old {package} is: {e}")
                continue
            if age < KERNEL_MIN_AGE_DAYS:
                out.append(f"{package} was published {age:.1f} days ago (minimum {KERNEL_MIN_AGE_DAYS})")
        host = self.pve("test -e /etc/kernel/proxmox-boot-pin && echo pinned; "
                        "dpkg --audit | grep -q . && echo broken; "
                        "df --output=avail -BM / | tail -1")
        if "pinned" in host:
            out.append("a kernel is pinned on Proxmox, so it wouldn't boot the new one")
        if "broken" in host:
            out.append("Proxmox has half-installed packages (dpkg --audit)")
        free = int(re.findall(r"(\d+)M", host)[-1])
        if free < 5000:
            out.append(f"only {free} MB free on Proxmox's root disk")
        for vmid, name in VMS.items():
            if not self.vm_running(vmid):
                out.append(f"VM {vmid} ({name}) isn't running")
            if not re.search(r"^onboot: 1$", self.pve(f"qm config {vmid}"), re.M):
                out.append(f"VM {vmid} ({name}) doesn't start on boot")
        return out

    def cluster_blockers(self):
        out = [f"node {n['metadata']['name']} isn't Ready and schedulable"
               for n in self.kube_json("nodes")["items"]
               if not self.node_ready(n) or n["spec"].get("unschedulable")]
        apps, alerts = self.unhealthy_apps(), self.alerts()
        if apps:
            out.append(f"ArgoCD apps not Synced and Healthy: {', '.join(apps)}")
        if alerts:
            out.append(f"alerts firing: {', '.join(alerts)}")
        for ns in CARVED_OUT:
            if self.replicas("deploy", ns, f"{ns}-standby") is not None:
                out.append(f"{ns}-standby exists: an earlier outage wasn't finished")
        if not out:  # it needs a healthy cluster to say anything useful
            rc, _, err = self.sys.run([NAS_OUTAGE, "plan"], 5 * MINUTE)
            if rc:
                out.append(f"nas-outage.sh plan failed: {err.strip()[-300:]}")
        return out

    def require_checked(self, updates, removals):
        """Aborts unless these are the packages the last `check` listed, which someone has
        reviewed. Proxmox refreshes its package lists on its own timers, so they can change
        between `check` and `start`."""
        try:
            checked = json.loads(self.checked_file.read_text())
        except FileNotFoundError:
            raise Abort("nobody has reviewed the pending packages: run `check` first") from None
        old = checked["updates"]
        changes = [f"{p} {v}" + (f" (was {old[p]})" if p in old else " (new)")
                   for p, v in updates.items() if old.get(p) != v]
        changes += [f"{p} (no longer pending)" for p in old if p not in updates]
        changes += [f"{p} (would now be removed)" for p in removals if p not in checked["removals"]]
        changes += [f"{p} (no longer removed)" for p in checked["removals"] if p not in removals]
        if changes:
            raise Abort("the pending packages have changed since the last `check`, so nobody has reviewed "
                        f"them: {', '.join(changes)}. Run `check` again")

    # --- the window -----------------------------------------------------------------

    def run(self):
        """The whole window. Returns True if it all worked."""
        if self.load().get("status") == "running" and not self.dry_run:
            # systemd restarted us after a crash: don't start over, put things back.
            self.problem("the script was interrupted")
            return self.finish()
        self.state = {}
        self.save(status="running", changed=False, started=self.sys.now().isoformat(), problems=[])
        try:
            self.prepare()
        except Exception as e:
            reason = str(e) if isinstance(e, (Abort, Failure)) else f"unexpected {type(e).__name__}: {e}"
            self.save(status="aborted", reason=reason)
            self.alert("Proxmox maintenance didn't start", f"{reason}\n\nNothing was stopped or upgraded.")
            return False
        self.ping("/start")
        try:
            self.stop_workloads()
            self.power_down()
            self.upgrade()
            self.reboot()
        except Failure as e:
            self.problem(f"during '{self.state['phase']}': {e}")
        except Exception as e:  # a bug here must still end in a restore
            self.problem(f"during '{self.state['phase']}': unexpected {type(e).__name__}: {e}")
        return self.finish()

    def prepare(self):
        """Everything that can fail while nothing is down yet."""
        self.phase("prepare")
        # No refresh: it could only find packages that nobody has reviewed.
        result = self.check(START_WINDOW, refresh=False)
        if result["verdict"] != "go":
            raise Abort("; ".join(result["reasons"]))
        self.require_checked(result["updates"], result["removals"])
        self.save(updates=result["updates"], old_kernel=result["running_kernel"])
        self.change(self.on_proxmox(
            "DEBIAN_FRONTEND=noninteractive apt-get -y -q -o DPkg::Lock::Timeout=300 "
            "--download-only full-upgrade"), 30 * MINUTE)
        # Again, in case the lists changed just before the download. From here on it doesn't
        # matter if they do: `upgrade` only installs what's already downloaded.
        self.require_checked(*self.pending())
        self.change(self.on_proxmox("/usr/local/sbin/proxmox-config-backup.sh"), 5 * MINUTE)
        self.change([ETCD_BACKUP], 15 * MINUTE)
        self.save(readonly_before=self.readonly_lines())
        # A CI runner isn't a Deployment, so nothing here can stop one, and its disruption
        # budget blocks the drain. A backup job could still be writing to the NAS.
        namespaces = self.volume_namespaces()

        def idle():
            busy = [j for j in self.kube_json("jobs", "-A")["items"]
                    if j["status"].get("active") and j["metadata"]["namespace"] in namespaces]
            return not busy and not self.kube_json("pods", "-n", RUNNERS_NS)["items"]
        self.wait("backup jobs and CI runners to finish", idle, 20 * MINUTE)

    def stop_workloads(self):
        self.phase("stop workloads")
        # ArgoCD first, or its self-heal undoes everything below.
        self.save(changed=True, argo_replicas=self.replicas(*ARGO) or 1)
        self.scale(*ARGO, 0)
        self.wait("ArgoCD's controller to stop", lambda: not self.kube_json(
            "pods", "-n", "argocd", "-l", "app.kubernetes.io/name=argocd-application-controller")["items"],
            5 * MINUTE)

        namespaces = self.volume_namespaces()
        inventory = []  # [kind, namespace, name, replicas (or suspend, for a CronJob)]
        for ns in namespaces:
            for item in self.kube_json("deploy,sts,cronjob", "-n", ns)["items"]:
                kind, spec = item["kind"].lower(), item["spec"]
                inventory.append([kind, ns, item["metadata"]["name"],
                                  spec.get("suspend", False) if kind == "cronjob" else spec.get("replicas", 1)])
        self.save(inventory=inventory)

        for kind, ns, name, _ in inventory:
            if kind == "cronjob":
                self.suspend(ns, name, True)
        # Deployments before StatefulSets: they include the operators that would scale
        # Prometheus and ClickHouse straight back up.
        for wanted, owner in (("deployment", "ReplicaSet"), ("statefulset", "StatefulSet")):
            for kind, ns, name, count in inventory:
                if kind == wanted and count:
                    self.scale(kind, ns, name, 0)
            self.wait(f"the {wanted}s' pods to stop", lambda owner=owner: not [
                p for p in self.kube_json("pods", "-A")["items"]
                if p["metadata"]["namespace"] in namespaces
                and any(o["kind"] == owner for o in p["metadata"].get("ownerReferences", []))
                and p["status"].get("phase") not in ("Succeeded", "Failed")], 10 * MINUTE)
        self.wait("every other volume to be released", lambda: not [
            ns for ns, _ in self.pods_with_volumes() if ns not in CARVED_OUT], 15 * MINUTE)

        self.phase("move restock-radar and ntfy to temporary storage")
        self.change([NAS_OUTAGE, "start"], 45 * MINUTE)
        self.wait("no pod to mount a volume", lambda: not self.pods_with_volumes(), 3 * MINUTE)

    def power_down(self):
        self.phase("drain and power down")
        for ns in CARVED_OUT:
            for p in self.kube_json("pods", "-n", ns, "-l", "homelab.jakerobb.org/standby=true")["items"]:
                if p["spec"].get("nodeName") == WORKER:
                    raise Failure(f"a stand-in is running on {WORKER}; draining it would delete its data")
        self.save(cordoned=True)
        self.change(["kubectl", "drain", WORKER, "--ignore-daemonsets", "--delete-emptydir-data",
                     "--timeout=900s"], 16 * MINUTE)
        self.save(powered_down=True, host_boot_id=self.boot_id())
        for vmid, name in VMS.items():
            self.change(self.on_proxmox(f"qm shutdown {vmid} --timeout 300"), 6 * MINUTE)
            self.wait(f"VM {vmid} ({name}) to stop", lambda v=vmid: not self.vm_running(v), MINUTE)

    def upgrade(self):
        self.phase("upgrade Proxmox")
        # As a unit on the host, so a dropped SSH connection can't kill dpkg halfway.
        # --no-download: install exactly what `prepare` fetched, or fail.
        apt = ("DEBIAN_FRONTEND=noninteractive apt-get -y -q --no-download "
               "-o DPkg::Lock::Timeout=300 -o Dpkg::Options::=--force-confdef "
               "-o Dpkg::Options::=--force-confold full-upgrade "
               ">/var/log/homelab-maintenance-upgrade.log 2>&1")
        self.change(self.on_proxmox(
            "systemd-run --quiet --wait --collect --unit=homelab-maintenance-upgrade "
            f"/bin/sh -c {shlex.quote(apt)}"), 45 * MINUTE)
        if self.dry_run:
            return
        newest = self.kernels()[1]
        # Don't reboot into something that can't boot.
        self.pve(f"test -s /boot/initrd.img-{newest} && grep -q vmlinuz-{newest} /boot/grub/grub.cfg "
                 "&& ! dpkg --audit | grep -q .")
        self.save(new_kernel=newest)

    def reboot(self):
        self.phase("reboot Proxmox")
        self.log("would reboot Proxmox" if self.dry_run else "rebooting Proxmox")
        if not self.dry_run:
            # The connection drops with the host, so the exit code means nothing.
            self.sys.run(self.on_proxmox("systemctl reboot"), 60)
        self.wait("Proxmox to come back", lambda: self.boot_id() != self.state["host_boot_id"], 12 * MINUTE)

    # --- putting it back ------------------------------------------------------------

    def finish(self):
        """Restore, verify, report. Returns True if the whole run was clean."""
        self.save(stuck=False)
        try:
            self.restore()
            self.verify()
        except Exception as e:
            kind = "" if isinstance(e, Failure) else f"unexpected {type(e).__name__}: "
            self.problem(f"during '{self.state.get('phase')}': {kind}{e}")
            self.save(stuck=True)
        return self.report()

    def restore(self):
        """Works from the actual state, so it's safe from any point and safe to repeat."""
        if not self.state.get("changed"):
            return
        if self.state.get("powered_down"):
            self.restore_vms()
        if self.state.get("cordoned"):
            self.phase("bring back the worker")
            try:
                self.wait(f"{WORKER} to be Ready", self.worker_ready, 15 * MINUTE)
                self.change(["kubectl", "uncordon", WORKER], tries=5)
                self.save(cordoned=False)
            except Failure as e:
                # The other workers can run everything, so carry on without it.
                self.problem(f"{WORKER} is still out of service: {e}")
                self.save(stuck=True)

        # Before handing restock-radar back, which waits for its poll cycle and can take a
        # while: nothing else should stay down for that.
        self.phase("restore workloads")
        for kind, ns, name, value in self.state.get("inventory", []):
            try:
                if kind == "cronjob":
                    self.suspend(ns, name, value)
                elif value:
                    self.scale(kind, ns, name, value)
            except Failure as e:
                self.problem(f"couldn't restore {kind} {ns}/{name}: {e}")
                self.save(stuck=True)

        # ArgoCD last: it would start the real restock-radar on its old database.
        self.save(argo_stopped=not self.hand_back())
        if self.state["argo_stopped"]:
            self.problem("restock-radar couldn't be moved back to the NAS. Its stand-in may hold the only "
                         "current database, so ArgoCD was left stopped: it would start the real one on the old copy")
            self.save(stuck=True)
            return
        self.scale(*ARGO, self.state["argo_replicas"])
        self.change(["kubectl", "-n", "argocd", "annotate", "application", "root",
                     "argocd.argoproj.io/refresh=normal", "--overwrite"], tries=5)

    def restore_vms(self):
        self.phase("bring back the VMs")
        # A day, because the fix can need someone at the KVM. The rest then happens by itself.
        self.wait("Proxmox to answer", lambda: bool(self.boot_id()), 24 * HOUR, nag=(
            MINUTE,
            "Proxmox isn't answering, so storage, Home Assistant and Authelia are down. If it didn't boot, "
            f"use the KVM to pick the old kernel ({self.state.get('old_kernel')}) under Advanced options in "
            "the boot menu. Everything else restores itself once the host is up."))
        expected = self.state.get("new_kernel")
        if expected and self.kernels()[0] != expected:
            self.problem(f"Proxmox is running kernel {self.kernels()[0]}, not {expected}")

        def all_running():
            stopped = [v for v in VMS if not self.vm_running(v)]
            for vmid in stopped:  # they start on boot, but not if we failed before the reboot
                self.sys.run(self.on_proxmox(f"qm start {vmid}"), 60)
            return not stopped
        self.wait("both VMs to run", all_running, 24 * HOUR, every=30, nag=(
            10 * MINUTE, f"Proxmox is up, but {WORKER} or HexOS won't start (see `qm list` there)."))
        self.wait("the NAS to serve iSCSI and NFS",
                  lambda: all(self.sys.port_open(NAS_HOST, p) for p in NAS_PORTS), 24 * HOUR, nag=(
                      15 * MINUTE, "HexOS is running, but isn't serving iSCSI and NFS. Check its console in "
                      "Proxmox. Everything else restores itself once it is."))
        if not self.dry_run:
            self.sys.sleep(60)  # the ports can open before every target is ready

    def worker_ready(self):
        """Ready, with a fresh heartbeat: a node that just lost power still says Ready."""
        lease = self.kube_json("lease", WORKER, "-n", "kube-node-lease")["spec"]["renewTime"]
        return self.age(lease) < 25 and self.node_ready(self.kube_json("node", WORKER))

    def age(self, timestamp):
        """Seconds since an RFC 3339 UTC timestamp. The fraction goes: Python can't parse
        nanoseconds."""
        then = dt.datetime.fromisoformat(re.sub(r"(\.\d+)?Z$", "+00:00", timestamp))
        return (self.sys.now() - then).total_seconds()

    def hand_back(self):
        """Moves restock-radar and ntfy back to the NAS. True if both are there."""
        self.phase("move restock-radar and ntfy back")
        if self.dry_run:
            self.change([NAS_OUTAGE, "finish", "--nas-up"])
            return True
        for attempt in range(3):
            if attempt:
                self.sys.sleep(2 * MINUTE)
            try:
                standby = self.replicas("deploy", "restock-radar", "restock-radar-standby")
                real = self.replicas("deploy", "restock-radar", "restock-radar")
                # The real one only ever runs while its database is the current one:
                # nas-outage.sh stops one copy before it starts the other, both ways.
                if real or standby is None:
                    self.tidy_carve_out(real)
                    return True
                self.change([NAS_OUTAGE, "finish", "--nas-up"], 2 * HOUR)
                return True
            except Failure as e:
                self.log(f"attempt {attempt + 1} failed: {e}")
        return False

    def tidy_carve_out(self, real):
        """Puts both apps back when `nas-outage.sh` stopped partway, or never ran."""
        for ns in CARVED_OUT:
            count = real if ns == "restock-radar" else self.replicas("deploy", ns, ns)
            if not count:
                self.scale("deploy", ns, ns, 1)
            if self.replicas("deploy", ns, f"{ns}-standby") is not None:
                self.change(["kubectl", "-n", ns, "delete", "deploy", f"{ns}-standby"])
        self.change(["kubectl", "-n", "restock-radar", "delete", "pod", "restock-radar-nas-helper",
                     "--ignore-not-found"])

    def scale(self, kind, ns, name, count):
        self.change(["kubectl", "-n", ns, "scale", kind, name, f"--replicas={count}"], tries=5)

    def suspend(self, ns, name, value):
        self.change(["kubectl", "-n", ns, "patch", "cronjob", name, "-p",
                     json.dumps({"spec": {"suspend": value}})], tries=5)

    def verify(self):
        """Is it all how we found it? Collects problems rather than stopping at the first."""
        if not self.state.get("changed"):
            return
        self.phase("verify")
        self.attempt("the stopped workloads to be back", lambda: not self.differences(), 25 * MINUTE)
        if not self.state["argo_stopped"]:
            self.attempt("ArgoCD to be on the latest commit, with every app Synced and Healthy",
                         lambda: self.argo_current() and not self.unhealthy_apps(), 25 * MINUTE)
            self.attempt("restock-radar to finish a poll", self.restock_radar_polling, 20 * MINUTE)
            self.attempt("alerts to clear", lambda: not self.alerts(), 20 * MINUTE)
        if self.dry_run:
            return
        for difference in self.differences():
            self.problem(difference)
            self.save(stuck=True)
        before = self.state.get("readonly_before", {})
        for node, count in self.readonly_lines().items():
            if count > before.get(node, 0):
                self.problem(f"a volume went read-only on {node} (see docs/proxmox-os-updates.md)")

    def attempt(self, what, ready, timeout):
        try:
            self.wait(what, ready, timeout, every=20)
        except Failure as e:
            self.problem(str(e))

    def differences(self):
        """What isn't back to how the inventory recorded it."""
        live = {(i["kind"].lower(), i["metadata"]["namespace"], i["metadata"]["name"]): i
                for i in self.kube_json("deploy,sts,cronjob", "-A")["items"]}
        out = []
        for kind, ns, name, value in self.state.get("inventory", []):
            item = live.get((kind, ns, name))
            if item is None:
                out.append(f"{kind} {ns}/{name} is gone")
            elif kind == "cronjob":
                if item["spec"].get("suspend", False) != value:
                    out.append(f"cronjob {ns}/{name} should have suspend={value}")
            else:
                ready = item["status"].get("readyReplicas", 0)
                if item["spec"].get("replicas", 1) != value or ready < value:
                    out.append(f"{kind} {ns}/{name} has {ready} of {value} replicas ready")
        return out

    def argo_current(self):
        head = self.query(["git", "-C", str(HOME / "dev" / "homelab"), "ls-remote", "origin", "refs/heads/main"])
        root = self.kube_json("application", "root", "-n", "argocd")
        return root["status"]["sync"].get("revision") == head.split()[0]

    def restock_radar_polling(self):
        health = json.loads(self.kube(
            "get", "--raw", "/api/v1/namespaces/restock-radar/services/restock-radar:http/proxy/health"))
        return bool(health.get("last_poll")) and self.age(health["last_poll"]) < 10 * MINUTE

    def report(self):
        problems, stuck = self.state["problems"], self.state["stuck"]
        self.save(status="stuck" if stuck else "failed" if problems else "done",
                  finished=self.sys.now().isoformat())
        details = (f"Kernel: {self.state.get('old_kernel')} -> {self.state.get('new_kernel', 'not upgraded')}\n"
                   f"Packages: {', '.join(self.state.get('updates', {})) or 'none'}\n"
                   f"Started: {self.state['started']}\nFinished: {self.state['finished']}\n"
                   f"Log: {self.dir / 'maintenance.log'} on rpi5-1")
        if not problems:
            hold = ("\nThe hold from the earlier failure is still there: ~/bin/proxmox-maintenance.py clear-hold"
                    if self.hold_file.exists() else "")
            self.alert("Proxmox maintenance succeeded", f"Everything is back as it was.{hold}\n\n{details}")
            self.ping()
            return True
        if not self.dry_run:
            self.hold_file.write_text(f"{self.state['finished']}: {problems[0]}\n")
        advice = ("Something may still be down. Fix the cause, then run on rpi5-1: "
                  "~/bin/proxmox-maintenance.py resume" if stuck else "Everything it stopped is running again.")
        listed = "\n".join(f"- {p}" for p in problems)
        self.alert("Proxmox maintenance needs you" if stuck else "Proxmox maintenance had problems",
                   f"{advice}\n{listed}\n\nIt won't run again until you clear the hold: "
                   f"~/bin/proxmox-maintenance.py clear-hold\n\n{details}", push=5 if stuck else 3)
        self.ping("/fail")
        return False


# --- commands ---------------------------------------------------------------------------

def launch(*args):
    """Runs this script again as a system unit, detached from whoever called it.
    on-abnormal: if it's killed, systemd starts it again and it goes straight to restoring."""
    cmd = ["sudo", "-n", "systemd-run", "--quiet", "--collect", f"--unit={UNIT}", f"--uid={os.getuid()}",
           f"--gid={os.getgid()}", f"--setenv=HOME={HOME}", f"--working-directory={HOME}",
           f"--property=EnvironmentFile=-{ENV_FILE}",
           "--property=Restart=on-abnormal", "--property=RestartSec=30",
           sys.executable, os.path.abspath(__file__), *args]
    rc = subprocess.run(cmd).returncode
    if rc == 0 and args[0] != "_skip":
        print(f"Started. Follow it with: tail -f {STATE_DIR}/maintenance.log")
    return rc


def main():
    # Neither cron nor systemd puts /usr/local/bin (kubectl, talosctl, sops) in PATH.
    os.environ["PATH"] = "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["check", "start", "skip", "status", "resume", "clear-hold",
                                            "_run", "_skip", "_resume"],
                        metavar="{check,start,skip,status,resume,clear-hold}")
    parser.add_argument("reason", nargs="?", help="skip: why")
    parser.add_argument("--scheduled", action="store_true",
                        help="check, start: also require the scheduled time (Tuesday, 4am)")
    parser.add_argument("--force", action="store_true",
                        help="check, start: skip the due and kernel-age checks, for a rehearsal or an urgent "
                             "fix. Everything else still has to pass")
    parser.add_argument("--dry-run", action="store_true",
                        help="check, start: change nothing; start logs what it would do, in the foreground")
    args = parser.parse_args()
    m = Maintenance(dry_run=args.dry_run, force=args.force, scheduled=args.scheduled)

    if args.command == "status":
        state = m.load()
        print(json.dumps({k: v for k, v in state.items() if k != "inventory"}, indent=2))
        active = subprocess.run(["systemctl", "is-active", "--quiet", UNIT]).returncode == 0
        print(f"Process: {'running' if active else 'not running'}")
        if state.get("status") == "running" and not active:
            print("The run was cut off. Finish it with: resume")
        if m.hold_file.exists():
            print(f"On hold: {m.hold_file.read_text().strip()}")
        return 0
    if args.command == "check":
        try:
            result = m.check()
        except Failure as e:
            result = {"verdict": "blocked", "reasons": [str(e)]}
        print(json.dumps(result, indent=2))
        return {"go": 0, "not-due": 10}.get(result["verdict"], 20)

    if args.command == "skip":
        if not args.reason:
            parser.error("skip needs a reason")
        return launch("_skip", args.reason)  # as a unit, because that's what has the email address
    if args.command == "_skip":
        m.alert("Proxmox maintenance skipped", f"{args.reason}\n\nNothing was changed. It tries again next Tuesday.")
        return 0

    # Everything below acts, so only one at a time. The lock goes with the process.
    lock = open(STATE_DIR / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("A run is already in progress.", file=sys.stderr)
        return 1
    if args.command == "_run" or args.dry_run:
        return 0 if m.run() else 1
    m.load()
    if args.command == "_resume":
        # The hold is already there for the first run's problems; this one reports its own.
        m.save(status="running", earlier_problems=m.state.get("problems", []), problems=[])
        return 0 if m.finish() else 1

    unfinished = m.state.get("status") in ("running", "stuck")
    if args.command == "resume":
        if not unfinished:
            print("Nothing to resume.", file=sys.stderr)
            return 1
        lock.close()
        return launch("_resume")
    if unfinished:
        print("The last run hasn't finished restoring. Run `resume` first.", file=sys.stderr)
        return 1
    if args.command == "clear-hold":
        m.hold_file.unlink(missing_ok=True)
        return 0
    lock.close()
    return launch("_run", *(["--scheduled"] if args.scheduled else []), *(["--force"] if args.force else []))


if __name__ == "__main__":
    sys.exit(main())
