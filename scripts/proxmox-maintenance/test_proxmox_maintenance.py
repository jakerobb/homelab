"""Runs proxmox-maintenance.py against a simulated homelab.

The point is the failure paths, which rehearsals can't cover: for every command that changes
something, what if it fails, and what if the script dies right there?

  python3 -m unittest discover -s scripts/proxmox-maintenance
"""
import contextlib
import datetime as dt
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("pm", Path(__file__).with_name("proxmox-maintenance.py"))
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)

TUESDAY_4AM = dt.datetime(2027, 1, 19, 4, 5, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
OLD, NEW = "7.0.14-34-pve", "7.0.14-36-pve"
RR, RRS = ("deployment", "restock-radar", "restock-radar"), ("deployment", "restock-radar", "restock-radar-standby")
NTFY, NTFYS = ("deployment", "ntfy", "ntfy"), ("deployment", "ntfy", "ntfy-standby")
ARGO = ("statefulset", "argocd", "argocd-application-controller")
KINDS = {"deploy": "deployment", "sts": "statefulset"}


class Killed(BaseException):
    """The script's process dying. A BaseException, so no `except Exception` sees it."""


class Violation(BaseException):
    """The script did something dangerous. Also a BaseException, so it can't be swallowed."""


def require(condition, message):
    if not condition:
        raise Violation(message)


class World(pm.System):
    """Just enough of the homelab to answer the script's commands and be changed by them."""

    def __init__(self):
        self.clock = 0.0
        self.workloads = {
            RR: 1, NTFY: 1, ARGO: 1,
            ("deployment", "monitoring", "operator"): 1, ("statefulset", "monitoring", "prometheus"): 1,
            ("deployment", "homeassistant", "homeassistant"): 1, ("deployment", "homeassistant", "unused"): 0,
            ("statefulset", "signoz", "clickhouse"): 1,
        }
        self.cronjobs = {("homeassistant", "backup"): False, ("signoz", "retired"): True}
        self.vms = {"101": True, "102": True}
        self.host_up, self.boots, self.kernel, self.installed = True, 1, OLD, OLD
        self.host_down_for = 60  # seconds a reboot takes
        self.back_at = 0
        self.uptime = 33 * 86400
        self.updates = {"proxmox-kernel-7.0.14-36-pve-signed": "7.0.14-36", "pve-container": "6.1.30"}
        self.removals, self.kernel_published = [], TUESDAY_4AM - dt.timedelta(days=20)
        self.unschedulable, self.firing = False, []
        self.database = "nas"  # who holds the current restock-radar database
        self.log, self.mails, self.mail_bodies, self.pushes, self.pings = [], [], [], [], []
        self.changes = 0
        self.intercept = lambda n, cmd: None  # "fail", "kill before", "kill after"

    # --- System's other methods

    def sleep(self, seconds):
        self.clock += seconds

    def monotonic(self):
        return self.clock

    def now(self):
        return TUESDAY_4AM + dt.timedelta(seconds=self.clock)

    def port_open(self, host, port):
        self.tick()
        return self.vms["102"]

    def mail_configured(self):
        return True

    def mail(self, subject, body):
        self.mails.append(subject)
        self.mail_bodies.append(body)

    def ntfy(self, title, message, priority):
        self.pushes.append(priority)

    def ping(self, suffix):
        self.pings.append(suffix)

    # --- commands

    def tick(self):
        if not self.host_up and self.clock >= self.back_at:
            self.host_up, self.boots, self.kernel, self.uptime = True, self.boots + 1, self.installed, 60
            self.vms = dict.fromkeys(self.vms, True)  # onboot

    def run(self, cmd, timeout=120):
        self.tick()
        line = " ".join(cmd)
        changes = re.search(r"kubectl (-n \S+ )?(scale|patch|drain|uncordon|annotate|delete|-n \S+ scale)|qm (shutdown|start)"
                            r"|systemctl reboot|systemd-run|download-only|backup\.sh|nas-outage\.sh (start|finish)", line)
        if not changes:
            return self.read(cmd, line)
        self.changes += 1
        action = self.intercept(self.changes, line)
        if action == "kill before":
            raise Killed
        if action == "fail":
            return 1, "", "injected failure"
        self.log.append(line)
        result = self.apply(cmd, line)
        if action == "kill after":
            raise Killed
        return result

    def apply(self, cmd, line):
        ok, bad = (0, "", ""), (1, "", "refused")
        if cmd[0] == "ssh":
            if not self.host_up:
                return 255, "", "unreachable"
            if m := re.search(r"qm (shutdown|start) (\d+)", line):
                self.vms[m[2]] = m[1] == "start"
                require(m[1] == "start" or not self.mounted(), f"NAS or worker stopped under {self.mounted()}")
            elif "systemd-run" in line:
                self.installed, self.updates = NEW, {}
            elif "systemctl reboot" in line:
                require(not any(self.vms.values()), "rebooted with VMs running")
                self.host_up, self.back_at = False, self.clock + self.host_down_for
            return ok
        if "nas-outage.sh" in line:
            return self.nas_outage(cmd[1])
        if cmd[0] != "kubectl":
            return ok
        if cmd[1] == "drain":
            self.unschedulable = True
        elif cmd[1] == "uncordon":
            self.unschedulable = False
        elif cmd[3] == "scale":
            key = (KINDS.get(cmd[4], cmd[4]), cmd[2], cmd[5])
            if key not in self.workloads:
                return bad
            self.workloads[key] = int(cmd[6].split("=")[1])
            if key == RR and self.workloads[RR]:
                require(self.database == "nas", "real restock-radar started on an old database")
        elif cmd[3] == "patch":
            self.cronjobs[cmd[2], cmd[5]] = json.loads(cmd[7])["spec"]["suspend"]
        elif cmd[3] == "delete" and cmd[4] == "deploy":
            require(cmd[5] != RRS[2] or self.database == "nas", "deleted the only current database")
            self.workloads.pop(("deployment", cmd[2], cmd[5]), None)
        require(not self.workloads[ARGO] or self.database == "nas", "ArgoCD running while the stand-in has the database")
        return ok

    def nas_outage(self, verb):
        if self.workloads[ARGO]:
            return 1, "", "ArgoCD is running"
        if verb == "start":
            self.workloads.update({RR: 0, RRS: 1, NTFY: 0, NTFYS: 1})
            self.database = "standby"
        else:
            if not self.vms["102"] or not self.workloads.get(RRS) or self.workloads[RR]:
                return 1, "", "refused"
            self.workloads.update({RR: 1, NTFY: 1})
            del self.workloads[RRS], self.workloads[NTFYS]
            self.database = "nas"
        return 0, "", ""

    def mounted(self):
        return [k for k, n in self.workloads.items() if n and k[1] != "argocd" and not k[2].endswith("-standby")]

    def read(self, cmd, line):
        def out(value):
            return 0, value if isinstance(value, str) else json.dumps(value), ""

        def items(*things):
            return out({"items": list(things)})

        if cmd[0] == "ssh":
            return self.read_host(cmd[-1]) if self.host_up else (255, "", "unreachable")
        if cmd[0] in ("talosctl", "git"):
            return out("abc123\trefs/heads/main" if cmd[0] == "git" else "")
        if "nas-outage.sh plan" in line:
            return out("")
        require(cmd[0] == "kubectl", line)
        if "alertmanager" in line:
            return out([{"labels": {"alertname": a, "severity": "warning"}, "status": {"state": "active"}}
                        for a in self.firing])
        if "restock-radar:http" in line:
            return out({"last_poll": self.utc()})
        if "--ignore-not-found" in cmd:
            n = self.workloads.get((KINDS[cmd[4]], cmd[2], cmd[5]))
            return out("" if n is None else {"spec": {"replicas": n}})
        what = cmd[2]
        ns = cmd[cmd.index("-n") + 1] if "-n" in cmd else None
        if what == "nodes":
            return items(self.node())
        if what == "node":
            return out(self.node())
        if what == "lease":
            return out({"spec": {"renewTime": self.utc() if self.vms["101"] else "2026-01-01T00:00:00.123456Z"}})
        if what == "pvc":
            return items(*({"metadata": {"namespace": n}} for n in
                           ("homeassistant", "monitoring", "ntfy", "restock-radar", "signoz")))
        if what == "applications":
            return items({"metadata": {"name": "root"},
                          "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}})
        if what == "application":
            return out({"status": {"sync": {"revision": "abc123"}}})
        if what == "deploy,sts,cronjob":
            found = [{"kind": k, "metadata": {"namespace": s, "name": n}, "spec": {"replicas": c},
                      "status": {"readyReplicas": c}} for (k, s, n), c in self.workloads.items()]
            found += [{"kind": "CronJob", "metadata": {"namespace": s, "name": n}, "spec": {"suspend": v}, "status": {}}
                      for (s, n), v in self.cronjobs.items()]
            return items(*(i for i in found if ns in (None, i["metadata"]["namespace"])))
        if what == "jobs":
            return items()
        if what == "pods":
            if "-l" in cmd:  # ArgoCD's controller, or the stand-ins
                if ns == "argocd":
                    return items(*([{}] if self.workloads[ARGO] else []))
                return items({"spec": {"nodeName": "talos-worker-studio"}})
            return items(*({"metadata": {"namespace": s, "name": n, "ownerReferences": [
                {"kind": "ReplicaSet" if k == "deployment" else "StatefulSet"}]}, "status": {"phase": "Running"},
                "spec": {"volumes": [{"persistentVolumeClaim": {}}]}} for k, s, n in self.mounted()
                if ns in (None, s)))
        raise Violation(f"unexpected command: {line}")

    def read_host(self, command):
        def ok(text):
            return 0, text, ""
        if "boot_id" in command:
            return ok(f"boot-{self.boots}")
        if "/proc/uptime" in command:
            return ok(f"{self.uptime} 0")
        if "uname -r" in command:
            return ok(f"{self.kernel}\n{self.installed}")
        if "-s full-upgrade" in command:
            return ok("\n".join([f"Inst {p} ({v} Proxmox [all])" for p, v in self.updates.items()]
                                + [f"Remv {p}" for p in self.removals]))
        if "--print-uris" in command:
            return ok(f"HTTP/1.1 200 OK\nLast-Modified: {self.kernel_published:%a, %d %b %Y %H:%M:%S %z}\n")
        if "qm status" in command:
            return ok("status: " + ("running" if self.vms[command.split()[-1]] else "stopped"))
        if "qm config" in command:
            return ok("cores: 8\nonboot: 1")
        if "df --output" in command:
            return ok(" 78000M")
        if re.search(r"reboot-required|apt-get -qq|test -s /boot/initrd", command):
            return ok("")
        raise Violation(f"unexpected command on Proxmox: {command}")

    def utc(self):
        return f"{self.now().astimezone(dt.timezone.utc):%Y-%m-%dT%H:%M:%S}.123456789Z"

    def node(self):
        return {"metadata": {"name": pm.WORKER, "labels": {}}, "spec": {"unschedulable": self.unschedulable},
                "status": {"conditions": [{"type": "Ready", "status": "True"}]}}

    def snapshot(self):
        return dict(self.workloads), dict(self.cronjobs), self.unschedulable, dict(self.vms), self.database


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def maintenance(self, world, name="run", **kw):
        return pm.Maintenance(system=world, state_dir=self.dir / name, **kw)

    def checked(self, world, name="run", **kw):
        """Ready to run: the packages have been listed by `check`, as they are before any window."""
        self.maintenance(world, name).check()
        return self.maintenance(world, name, **kw)


class CheckTest(Case):
    def verdict(self, world=None, **kw):
        result = self.maintenance(world or World(), **kw).check()
        return result["verdict"], " ".join(result["reasons"])

    def test_go(self):
        self.assertEqual(self.verdict(scheduled=True), ("go", ""))

    def test_not_due_soon_after_a_boot_unless_forced(self):
        w = World()
        w.uptime = 26 * 86400
        self.assertEqual(self.verdict(w)[0], "not-due")
        self.assertEqual(self.verdict(w, force=True)[0], "go")

    def test_due_every_fourth_tuesday(self):
        w = World()
        w.uptime = 28 * 86400 - 20 * 60  # the last window rebooted 20 minutes after it started
        self.assertEqual(self.verdict(w)[0], "go")

    def test_not_due_without_anything_that_needs_a_reboot(self):
        w = World()
        w.updates = {"pve-container": "6.1.30"}
        self.assertEqual(self.verdict(w)[0], "not-due")
        w.installed = NEW  # already installed, not running yet
        self.assertEqual(self.verdict(w)[0], "go")

    def test_late_catch_up_run_does_nothing(self):
        for late in (dt.timedelta(hours=5), dt.timedelta(days=1)):
            w = World()
            w.clock = late.total_seconds()
            self.assertEqual(self.verdict(w, scheduled=True)[0], "not-due")

    def test_blockers(self):
        for expected, change in {
            "published 2.0 days ago": lambda w: setattr(w, "kernel_published", TUESDAY_4AM - dt.timedelta(days=2)),
            "remove packages: proxmox-ve": lambda w: w.removals.append("proxmox-ve"),
            "alerts firing: Bad": lambda w: w.firing.append("Bad"),
            "isn't Ready and schedulable": lambda w: setattr(w, "unschedulable", True),
            "earlier outage": lambda w: w.workloads.update({RRS: 1}),
            "VM 102 (hexos) isn't running": lambda w: w.vms.update({"102": False}),
        }.items():
            with self.subTest(expected):
                w = World()
                change(w)
                verdict, reasons = self.verdict(w)
                self.assertEqual(verdict, "blocked")
                self.assertIn(expected, reasons)

    def test_blocked_run_changes_nothing(self):
        w = World()
        w.firing.append("Bad")
        self.assertFalse(self.maintenance(w).run())
        self.assertEqual(w.changes, 0)
        self.assertEqual(w.mails, ["Proxmox maintenance didn't start"])
        self.assertFalse((self.dir / "run" / "HOLD").exists())


class RunTest(Case):
    def hold(self, name="run"):
        return (self.dir / name / "HOLD").exists()

    def test_success(self):
        w = World()
        before = w.snapshot()
        self.assertTrue(self.checked(w, scheduled=True).run())
        self.assertEqual(w.snapshot(), before)
        self.assertEqual((w.kernel, w.boots), (NEW, 2))
        self.assertEqual((w.mails, w.pushes), (["Proxmox maintenance succeeded"], []))
        self.assertEqual(w.pings, ["/start", ""])
        self.assertFalse(self.hold())
        order = [next(i for i, line in enumerate(w.log) if text in line) for text in (
            "argocd-application-controller --replicas=0", "scale deployment operator --replicas=0",
            "scale statefulset prometheus --replicas=0", "nas-outage.sh start", "drain", "qm shutdown 101",
            "qm shutdown 102", "systemd-run", "systemctl reboot", "uncordon",
            "scale statefulset clickhouse --replicas=1", "nas-outage.sh finish",
            "argocd-application-controller --replicas=1")]
        self.assertEqual(order, sorted(order))

    def assert_not_started(self, w, *reasons):
        """Aborted in `prepare`: nothing stopped, no hold, and an email that says why."""
        state = json.loads((self.dir / "run" / "state.json").read_text())
        self.assertEqual((state["status"], state["changed"]), ("aborted", False))
        self.assertEqual((w.mails, w.pings, w.boots), (["Proxmox maintenance didn't start"], [], 1))
        self.assertFalse(self.hold())
        for reason in reasons:
            self.assertIn(reason, w.mail_bodies[0])

    def test_packages_that_changed_since_the_check_are_not_installed(self):
        kernel = "proxmox-kernel-7.0.14-36-pve-signed"
        for expected, change in {
            "pve-qemu-kvm 11.0.3-1 (new)": lambda w: w.updates.update({"pve-qemu-kvm": "11.0.3-1"}),
            "pve-container 6.1.31 (was 6.1.30)": lambda w: w.updates.update({"pve-container": "6.1.31"}),
            "pve-container (no longer pending)": lambda w: w.updates.pop("pve-container"),
            f"{kernel} 7.0.14-36+1 (was 7.0.14-36)": lambda w: w.updates.update({kernel: "7.0.14-36+1"}),
        }.items():
            with self.subTest(expected):
                w = World()
                m = self.checked(w)
                before = w.snapshot()
                change(w)
                self.assertFalse(m.run())
                self.assert_not_started(w, expected)
                self.assertEqual((w.changes, w.snapshot()), (0, before))
                # Checking again, which is when the new list gets reviewed, clears the way.
                self.assertTrue(self.checked(w).run())

    def test_packages_that_change_during_the_download_are_not_installed(self):
        w = World()
        before = w.snapshot()

        def refresh(n, line):
            if "--download-only" in line:
                w.updates["pve-qemu-kvm"] = "11.0.3-1"
        w.intercept = refresh
        self.assertFalse(self.checked(w).run())
        self.assert_not_started(w, "pve-qemu-kvm 11.0.3-1 (new)")
        self.assertEqual((len(w.log), w.snapshot()), (1, before))  # only the download

    def test_does_not_start_without_a_check(self):
        w = World()
        self.assertFalse(self.maintenance(w, force=True).run())
        self.assert_not_started(w, "run `check` first")
        self.assertEqual(w.changes, 0)

    def test_only_a_check_that_refreshed_the_lists_counts(self):
        w = World()
        self.maintenance(w, dry_run=True).check()
        self.assertFalse((self.dir / "run" / "checked.json").exists())

    def test_dry_run_changes_nothing(self):
        w = World()
        self.assertTrue(self.checked(w, dry_run=True).run())
        self.assertEqual((w.changes, w.mails, w.pings), (0, [], []))
        self.assertFalse((self.dir / "run" / "state.json").exists())

    def total_changes(self):
        w = World()
        self.checked(w, "count").run()
        return w.changes

    def test_any_command_failing_for_good_still_restores(self):
        for n in range(1, self.total_changes() + 1):
            w = World()
            before = w.snapshot()
            broken = []

            def intercept(i, line, n=n, broken=broken):
                if i == n:
                    broken.append(line)
                # Fail it again if it's retried, but let restoring undo it.
                return "fail" if line in broken and i < n + 5 else None
            w.intercept = intercept
            name = f"fail-{n}"
            clean = self.checked(w, name).run()
            with self.subTest(n=n, command=broken[0]):
                if clean:  # a retry got past it, or the reboot command's exit code was ignored
                    self.assertEqual(w.snapshot(), before)
                    continue
                state = json.loads((self.dir / name / "state.json").read_text())
                if state["status"] == "stuck":
                    self.assertTrue(self.hold(name))
                    self.assertIn(5, w.pushes)
                    w.intercept = lambda i, line: None
                    self.resume(w, name)
                self.assertEqual(w.snapshot(), before)

    def test_dying_anywhere_then_restarting_restores(self):
        for when in ("kill before", "kill after"):
            for n in range(1, self.total_changes() + 1):
                w = World()
                before = w.snapshot()
                killed = []

                def intercept(i, line, n=n, killed=killed, when=when):
                    if i == n:
                        killed.append(line)
                        return when
                w.intercept = intercept
                name = f"{when}-{n}"
                with self.assertRaises(Killed):
                    self.checked(w, name).run()
                with self.subTest(when=when, n=n, command=killed[0]):
                    self.assertFalse(self.maintenance(w, name).run())  # what systemd does
                    self.assertEqual(w.snapshot(), before)
                    self.assertTrue(self.hold(name))

    def resume(self, world, name):
        m = self.maintenance(world, name)
        m.load()
        m.save(status="running", problems=[])
        return m.finish()

    def test_failed_upgrade_does_not_reboot(self):
        w = World()
        before = w.snapshot()
        w.intercept = lambda n, line: "fail" if "systemd-run" in line else None
        self.assertFalse(self.checked(w).run())
        self.assertEqual((w.boots, w.snapshot()), (1, before))
        self.assertTrue(self.hold())

    def test_host_that_needs_the_kvm_restores_itself_afterwards(self):
        w = World()
        before = w.snapshot()
        w.host_down_for = 5 * pm.HOUR
        self.assertFalse(self.checked(w).run())
        self.assertIn("Proxmox maintenance needs you", w.mails)
        self.assertIn(5, w.pushes)
        self.assertEqual(w.snapshot(), before)

    def test_carve_out_cut_off_partway(self):
        """nas-outage.sh itself dying: before `start` stopped the real app, and after
        `finish` started it again. Either way the real one has the current database."""
        for verb, leftover in (("start", 1), ("finish", 0)):
            with self.subTest(verb):
                w = World()
                before = w.snapshot()

                def partway(called, w=w, verb=verb, leftover=leftover):
                    if called != verb:
                        return World.nas_outage(w, called)
                    w.workloads.update({RR: 1, RRS: leftover, NTFY: 0, NTFYS: 1})
                    w.database = "nas"
                    return 1, "", "cut off"
                w.nas_outage = partway
                self.assertEqual(self.checked(w, verb).run(), verb == "finish")
                self.assertEqual(w.snapshot(), before)

    def test_argocd_stays_off_if_restock_radar_cannot_be_moved_back(self):
        w = World()
        before = w.snapshot()
        w.intercept = lambda n, line: "fail" if "nas-outage.sh finish" in line else None
        self.assertFalse(self.checked(w).run())
        self.assertEqual((w.workloads[ARGO], w.database), (0, "standby"))
        self.assertEqual(w.workloads["deployment", "homeassistant", "homeassistant"], 1)
        w.intercept = lambda n, line: None
        self.assertTrue(self.resume(w, "run"))
        self.assertEqual(w.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
