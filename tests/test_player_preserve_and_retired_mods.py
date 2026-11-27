"""Regression tests for player preservation and retiredOfficialMods cleanup
(2026-11-24 / 2026-11-25 production hotfixes merged into both engines)."""
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

if sys.platform == "darwin":
    tempfile.tempdir = os.path.realpath(tempfile.gettempdir())

ROOT = Path(__file__).resolve().parents[1]
PY_UPDATER = ROOT / "tools" / "player-update-generic.py"
PS_UPDATER = ROOT / "tools" / "player-update-generic.ps1"
PS = os.environ.get("UPDATER_TEST_POWERSHELL") or (shutil.which("powershell.exe") if os.name == "nt" else None)


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def file_row(rel: str, data: bytes) -> dict:
    return {"path": rel, "size": len(data), "sha1": sha1_bytes(data)}


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class PlayerPreserveAndRetiredModsTests(unittest.TestCase):
    def _engines(self):
        engines = ["python"]
        if PS:
            engines.append("powershell")
        return engines

    def _run_engine(self, engine: str, instance: Path, manifest_url: str) -> subprocess.CompletedProcess:
        if engine == "python":
            cmd = [sys.executable, "-X", "utf8", str(PY_UPDATER), "--instance-dir", str(instance), "--manifest-url", manifest_url]
        else:
            cmd = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS_UPDATER), "-InstanceDir", str(instance), "-ManifestUrl", manifest_url, "-NoPause"]
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        return subprocess.run(cmd, cwd=str(instance), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=90)

    def _base_manifest(self, url: str, files: list, cleanup: dict, extra: dict | None = None) -> dict:
        manifest = {
            "format": 2,
            "packId": "test-pack",
            "packName": "Test Pack",
            "version": "2.27.109",
            "updateUrl": url,
            "preservePlayerCustomizations": True,
            "preserveLocalChangeGlobs": ["options.txt", "config/**"],
            "preserveLocalDeletionGlobs": ["options.txt", "mods/**"],
            "additiveDirs": ["resourcepacks"],
            "preferredDownloadSources": {},
            "downloadWorkers": 1,
            "launcher": {},
            "serverList": {},
            "playerOptions": {"apply": "missing", "targets": ["options.txt"]},
            "cleanup": cleanup,
            "files": files,
        }
        if extra:
            manifest.update(extra)
        return manifest

    def test_retired_official_mods_and_player_preservation(self):
        current_mod = "mods/current-mod-2.0.jar"
        current_bytes = b"official-current-mod-v2"
        retired_mod = "mods/retired-mod-1.0.jar"
        retired_bytes = b"official-retired-mod-v1"
        personal_mod = "mods/personal-addon.jar"
        personal_bytes = b"player-owned-mod"
        forced_non_mod = "config/obsolete-marker.txt"
        forced_non_mod_bytes = b"remove-me"
        # CRLF + BOM + custom keybinding + missing default option to exercise set_option_line
        initial_options = b"\xef\xbb\xbfversion:3955\r\nlang:zh_cn\r\nkey_key.jump:key.keyboard.g\r\n"

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            web = tmp / "web"
            put(web / current_mod, current_bytes)

            with http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(web))) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    base_url = f"http://127.0.0.1:{server.server_port}"
                    ok_url = f"{base_url}/server-manifest.json"
                    bad_url = f"{base_url}/missing/server-manifest.json"

                    cleanup = {
                        "removeConnectorCache": False,
                        "disableDuplicateMods": False,
                        "retiredOfficialMods": [file_row(retired_mod, retired_bytes)],
                    }
                    manifest_ok = self._base_manifest(
                        ok_url,
                        [file_row(current_mod, current_bytes)],
                        cleanup,
                        extra={
                            "forceDeleteGlobs": ["mods/personal-*.jar", forced_non_mod],
                            "playerOptions": {"apply": "missing-keys", "targets": ["options.txt"], "defaults": {"fullscreen": "false"}},
                        },
                    )
                    put(web / "server-manifest.json", json.dumps(manifest_ok).encode("utf-8"))

                    manifest_bad = dict(manifest_ok, updateUrl=bad_url)
                    put(web / "missing" / "server-manifest.json", json.dumps(manifest_bad).encode("utf-8"))

                    for engine in self._engines():
                        for scene in ("no-state", "modified-identity", "failed-download"):
                            with self.subTest(engine=engine, scene=scene):
                                inst = tmp / f"{engine}-{scene}"
                                put(inst / personal_mod, personal_bytes)
                                put(inst / forced_non_mod, forced_non_mod_bytes)
                                put(inst / "options.txt", initial_options)
                                retired_payload = (b"X" + retired_bytes[1:]) if scene == "modified-identity" else retired_bytes
                                put(inst / retired_mod, retired_payload)

                                url = bad_url if scene == "failed-download" else ok_url
                                proc = self._run_engine(engine, inst, url)

                                if scene == "failed-download":
                                    self.assertNotEqual(proc.returncode, 0, proc.stdout)
                                    self.assertTrue((inst / retired_mod).is_file())
                                    self.assertEqual((inst / retired_mod).read_bytes(), retired_payload)
                                    self.assertEqual((inst / personal_mod).read_bytes(), personal_bytes)
                                    self.assertEqual((inst / "options.txt").read_bytes(), initial_options)
                                    continue

                                self.assertEqual(proc.returncode, 0, proc.stdout)
                                self.assertEqual((inst / current_mod).read_bytes(), current_bytes)
                                # forceDeleteGlobs must not remove player mods/*, but still removes non-mod targets
                                self.assertEqual((inst / personal_mod).read_bytes(), personal_bytes)
                                self.assertFalse((inst / forced_non_mod).exists())

                                if scene == "no-state":
                                    self.assertFalse((inst / retired_mod).exists())
                                    backups = list((inst / ".portable-sync-backups").glob(f"*/{retired_mod}"))
                                    self.assertEqual(len(backups), 1)
                                    self.assertEqual(backups[0].read_bytes(), retired_bytes)
                                else:
                                    self.assertTrue((inst / retired_mod).is_file())
                                    self.assertEqual((inst / retired_mod).read_bytes(), retired_payload)

                                # options.txt must keep BOM, CRLF, existing settings, and append missing default
                                opts = (inst / "options.txt").read_bytes()
                                self.assertTrue(opts.startswith(b"\xef\xbb\xbf"))
                                self.assertIn(b"lang:zh_cn\r\n", opts)
                                self.assertIn(b"key_key.jump:key.keyboard.g\r\n", opts)
                                self.assertIn(b"fullscreen:false\r\n", opts)
                                self.assertEqual(list(inst.glob("*.tmp")), [])
                finally:
                    server.shutdown()
                    thread.join(timeout=5)

    def test_invalid_retired_official_mods_manifest_is_rejected(self):
        bad_entries = [
            {"path": "config/not-a-mod.jar", "size": 10, "sha1": "a" * 40},
            {"path": "mods/../escape.jar", "size": 10, "sha1": "a" * 40},
            {"path": "mods/bad-hash.jar", "size": 10, "sha1": "not-a-sha1"},
            {"path": "mods/zero-size.jar", "size": 0, "sha1": "a" * 40},
        ]
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            web = tmp / "web"
            web.mkdir()
            with http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(web))) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    for idx, entry in enumerate(bad_entries):
                        url = f"http://127.0.0.1:{server.server_port}/bad-{idx}.json"
                        manifest = self._base_manifest(
                            url,
                            [],
                            {"removeConnectorCache": False, "disableDuplicateMods": False, "retiredOfficialMods": [entry]},
                        )
                        put(web / f"bad-{idx}.json", json.dumps(manifest).encode("utf-8"))
                        for engine in self._engines():
                            with self.subTest(engine=engine, idx=idx, entry=entry):
                                inst = tmp / f"bad-{engine}-{idx}"
                                inst.mkdir(parents=True, exist_ok=True)
                                proc = self._run_engine(engine, inst, url)
                                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                finally:
                    server.shutdown()
                    thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
