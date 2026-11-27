"""Tests for server maintainability upgrades:
- secure-update-server.py event logging (errors/slow, no token/IP leak) & loopback /healthz + /status probe
- scex-ops.py status, snapshot, history, retire-scan, rollback (dry-run & reversible), events, health hint
- ops_web_ui.py loopback restriction, read endpoints, CSRF protection, and write endpoints
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def make_published(public_dir: Path, version: str, files_map: dict[str, bytes], extra_cleanup: dict | None = None) -> dict:
    rows = []
    for rel, content in sorted(files_map.items()):
        put(public_dir / Path(*rel.split("/")), content)
        rows.append({"path": rel, "size": len(content), "sha1": sha1_bytes(content)})
    cleanup = {"removeConnectorCache": True, "disableDuplicateMods": False}
    if extra_cleanup:
        cleanup.update(extra_cleanup)
    manifest = {
        "format": 2,
        "packId": "test-pack",
        "packName": "Test Pack",
        "version": version,
        "updaterRevision": f"rev-{version}",
        "cleanup": cleanup,
        "files": rows,
    }
    put(public_dir / "server-manifest.json", (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    return manifest


def load_tool(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SecureServerObservabilityTests(unittest.TestCase):
    def test_admin_probe_and_event_log_without_token_leak(self):
        token = "SecretTokenValue1234567890abcd"
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            public = tmp / "public"
            logs = tmp / "logs"
            make_published(public, "2.27.99", {
                "mods/demo-1.0.jar": b"demo-jar-content",
                "_updater/player-update-generic.py": b'UPDATER_VERSION = "2.27.53"\n',
            })
            port = free_port()
            admin_port = free_port()
            proc = subprocess.Popen(
                [
                    sys.executable, str(TOOLS / "secure-update-server.py"),
                    "--directory", str(public),
                    "--port", str(port),
                    "--bind", "127.0.0.1",
                    "--token", token,
                    "--access-log-dir", str(logs),
                    "--admin-port", str(admin_port),
                    "--slow-ms", "1",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                deadline = time.time() + 10
                while time.time() < deadline:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{admin_port}/healthz", timeout=1) as resp:
                            health = json.loads(resp.read().decode("utf-8"))
                            if health.get("ok"):
                                break
                    except OSError:
                        time.sleep(0.1)
                else:
                    self.fail("admin /healthz did not become ready")

                # Public port still blocks missing token
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/server-manifest.json", timeout=3)
                self.assertEqual(ctx.exception.code, 404)

                # Valid manifest fetch
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/{token}/server-manifest.json", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)

                # Valid token but missing file -> logged as error event without token
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/{token}/mods/missing.jar", timeout=3)
                self.assertEqual(ctx2.exception.code, 404)

                with urllib.request.urlopen(f"http://127.0.0.1:{admin_port}/status", timeout=3) as resp:
                    status = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(status["ok"])
                self.assertEqual(status["engineVersion"], "2.27.53")
                self.assertEqual(status["manifest"]["version"], "2.27.99")
                self.assertEqual(status["counters"]["authMissCount"], 1)
                self.assertEqual(status["counters"]["manifestRequests"], 1)
                self.assertGreaterEqual(status["counters"]["errorCount"], 1)
                self.assertTrue(any(ev["path"] == "mods/missing.jar" and ev["status"] == 404 for ev in status["recentEvents"]))

                event_files = list(logs.glob("update-events-*.log"))
                self.assertEqual(len(event_files), 1)
                log_text = event_files[0].read_text(encoding="utf-8")
                self.assertIn("mods/missing.jar", log_text)
                self.assertNotIn(token, log_text)
                self.assertNotIn("127.0.0.1", log_text)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


class ScexOpsAndWebUITests(unittest.TestCase):
    def test_snapshot_retire_scan_and_reversible_rollback(self):
        ops = load_tool("test_scex_ops", "scex-ops.py")
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            public = tmp / "public"
            history = tmp / "history"
            logs = tmp / "logs"

            old_mod_bytes = b"old-official-mod-v1"
            kept_mod_bytes = b"kept-official-mod-v1"
            new_mod_bytes = b"new-official-mod-v2"

            # Release v1.0.0 and snapshot it
            make_published(public, "1.0.0", {
                "mods/old-mod-1.0.jar": old_mod_bytes,
                "mods/kept-mod-1.0.jar": kept_mod_bytes,
            })
            snap1 = ops.create_snapshot(public, history, note="release-1.0.0")
            self.assertEqual(snap1["version"], "1.0.0")
            self.assertEqual(snap1["fileCount"], 2)

            # Release v1.0.1 removes old-mod-1.0.jar and adds new-mod-2.0.jar
            (public / "mods" / "old-mod-1.0.jar").unlink()
            make_published(public, "1.0.1", {
                "mods/kept-mod-1.0.jar": kept_mod_bytes,
                "mods/new-mod-2.0.jar": new_mod_bytes,
            })

            # retire-scan dry run then apply
            preview = ops.scan_retired_mods(public, history, apply=False)
            self.assertEqual(preview["addedCount"], 1)
            self.assertEqual(preview["added"][0]["path"], "mods/old-mod-1.0.jar")
            self.assertFalse(preview["applied"])

            applied = ops.scan_retired_mods(public, history, apply=True)
            self.assertTrue(applied["applied"])
            self.assertEqual(applied["totalCount"], 1)
            cur_manifest = ops.read_json(public / "server-manifest.json")
            self.assertEqual(len(cur_manifest["cleanup"]["retiredOfficialMods"]), 1)

            # Rollback dry-run to 1.0.0
            rb_preview = ops.rollback_snapshot(public, history, "1.0.0", dry_run=True)
            self.assertEqual(rb_preview["toVersion"], "1.0.0")
            self.assertEqual(rb_preview["restore"], ["mods/old-mod-1.0.jar"])
            self.assertEqual(rb_preview["remove"], ["mods/new-mod-2.0.jar"])
            self.assertTrue((public / "mods" / "new-mod-2.0.jar").is_file())

            # Real rollback to 1.0.0
            rb = ops.rollback_snapshot(public, history, "1.0.0", dry_run=False)
            self.assertIsNotNone(rb["preSnapshot"])
            self.assertEqual(ops.read_json(public / "server-manifest.json")["version"], "1.0.0")
            self.assertEqual((public / "mods" / "old-mod-1.0.jar").read_bytes(), old_mod_bytes)
            self.assertFalse((public / "mods" / "new-mod-2.0.jar").exists())

            # Reversible: roll forward back to pre-rollback snapshot (v1.0.1)
            rb_back = ops.rollback_snapshot(public, history, rb["preSnapshot"]["id"], dry_run=False)
            self.assertEqual(rb_back["toVersion"], "1.0.1")
            self.assertEqual((public / "mods" / "new-mod-2.0.jar").read_bytes(), new_mod_bytes)
            self.assertFalse((public / "mods" / "old-mod-1.0.jar").exists())

            # Status summary works cleanly
            status = ops.collect_status(public, logs, history)
            self.assertEqual(status["manifest"]["version"], "1.0.1")
            self.assertGreaterEqual(status["historyCount"], 3)

    def test_rollback_succeeds_even_when_current_published_file_is_corrupted(self):
        ops = load_tool("test_scex_ops_corrupt", "scex-ops.py")
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            public, history = tmp / "public", tmp / "history"
            good_bytes = b"good-mod-content-v1"
            make_published(public, "1.0.0", {"mods/a.jar": good_bytes})
            ops.create_snapshot(public, history, note="good-1.0.0")

            # Corrupt the currently published file on disk
            (public / "mods" / "a.jar").write_bytes(b"CORRUPTED-BYTES")

            preview = ops.rollback_snapshot(public, history, "1.0.0", dry_run=True)
            self.assertEqual(preview["restore"], ["mods/a.jar"])
            self.assertEqual(preview["corruptedCurrent"], [{"path": "mods/a.jar", "reason": "sha1_mismatch"}])

            rb = ops.rollback_snapshot(public, history, "1.0.0", dry_run=False)
            self.assertEqual((public / "mods" / "a.jar").read_bytes(), good_bytes)
            self.assertIsNotNone(rb["preSnapshot"])
            self.assertEqual(rb["preSnapshot"]["corruptedCount"], 1)

            # A second rollback by version "1.0.0" must skip the corrupted pre-rollback snapshot
            preview2 = ops.rollback_snapshot(public, history, "1.0.0", dry_run=True)
            self.assertNotEqual(preview2["snapshotId"], rb["preSnapshot"]["id"])
            self.assertEqual(preview2["restore"], [])
            # Explicitly targeting the corrupted snapshot ID must be refused
            with self.assertRaises(ValueError):
                ops.rollback_snapshot(public, history, rb["preSnapshot"]["id"], dry_run=False)

    def test_retire_scan_rejects_mismatched_pack_id(self):
        ops = load_tool("test_scex_ops_pack", "scex-ops.py")
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            public, history = tmp / "public", tmp / "history"
            make_published(public, "1.0.0", {"mods/a.jar": b"aaa"})
            other_manifest = tmp / "other-manifest.json"
            other_manifest.write_text(json.dumps({
                "packId": "other-unrelated-pack",
                "version": "1.0.0",
                "files": [{"path": "mods/other-mod.jar", "size": 5, "sha1": sha1_bytes(b"12345")}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                ops.scan_retired_mods(public, history, extra_manifests=[other_manifest], apply=False)
            # Missing packId in external manifest must also be rejected when current manifest has packId
            nameless_manifest = tmp / "nameless-manifest.json"
            nameless_manifest.write_text(json.dumps({
                "version": "1.0.0",
                "files": [{"path": "mods/mystery.jar", "size": 5, "sha1": sha1_bytes(b"12345")}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                ops.scan_retired_mods(public, history, extra_manifests=[nameless_manifest], apply=False)

    def test_web_ui_loopback_and_csrf_protection(self):
        ui = load_tool("test_ops_web_ui", "ops_web_ui.py")
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            public, logs, history = tmp / "public", tmp / "logs", tmp / "history"
            make_published(public, "2.0.0", {"mods/a.jar": b"aaa"})

            with self.assertRaises(ValueError):
                ui.create_server(public, logs, history, bind="0.0.0.0", port=0)

            server = ui.create_server(public, logs, history, bind="127.0.0.1", port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as resp:
                    html = resp.read().decode("utf-8")
                    self.assertIn("SCEX 更新器服务端控制台", html)

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=3) as resp:
                    st = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(st["manifest"]["version"], "2.0.0")

                # POST without CSRF token must be rejected
                req_bad = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/snapshot",
                    data=b'{"note":"blocked"}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_bad, timeout=3)
                self.assertEqual(ctx.exception.code, 403)

                # POST with CSRF token succeeds
                req_ok = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/snapshot",
                    data=b'{"note":"ui-snap"}',
                    headers={"Content-Type": "application/json", "X-CSRF-Token": server.csrf_token},
                    method="POST",
                )
                with urllib.request.urlopen(req_ok, timeout=3) as resp:
                    snap = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(snap["version"], "2.0.0")

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/history", timeout=3) as resp:
                    hist = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(hist["items"]), 1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
