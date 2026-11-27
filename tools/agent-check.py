#!/usr/bin/env python3
"""Fast static guardrails and changed-file targeted test runner for coding agents (AGENT_CHECK_V1).

Usage:
    python tools/agent-check.py [--changed] [--json]
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
TESTS = ROOT / "tests"

CLIENT_PS1_FILES = (
    "player-update-generic.ps1",
    "portable-stage-daemon.ps1",
    "player-self-repair.ps1",
    "portable-windows-repair.ps1",
    "portable-bootstrap-refresh.ps1",
)
AV_FORBIDDEN_RE = re.compile(r"\b(?:FromBase64String|GZipStream|Invoke-Expression|IEX)\b", re.I)
PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
LF_SUFFIXES = {".py", ".sh", ".command", ".md", ".json"}

TEST_MAP = {
    "tools/player-update-generic.py": ["test_updater", "test_player_preserve_and_retired_mods", "test_server_list_merge", "test_url_rules"],
    "tools/player-update-generic.ps1": ["test_updater", "test_player_preserve_and_retired_mods", "test_server_list_merge", "test_url_rules"],
    "tools/portable-stage-daemon.py": ["test_manifest_cache", "test_server_list_merge", "test_helper_updates"],
    "tools/portable-stage-daemon.ps1": ["test_manifest_cache", "test_server_list_merge", "test_powershell_stage_preflight"],
    "tools/secure-update-server.py": ["test_updater", "test_transport_ranges", "test_manifest_cache", "test_server_maintainability"],
    "tools/scex-ops.py": ["test_server_maintainability"],
    "tools/ops_web_ui.py": ["test_server_maintainability"],
    "tools/agent-check.py": ["test_agent_tooling"],
    "tools/gen-codebase-map.py": ["test_agent_tooling"],
    "tools/release-updater.py": ["test_release_tools"],
    "tools/bump-updater-version.py": ["test_release_tools", "test_agent_tooling"],
    "tools/update-adoption.py": ["test_release_tools", "test_agent_tooling"],
    "tools/portable_server.py": ["test_portable_server"],
    "tools/portable-publish.ps1": ["test_updater", "test_scex_ux", "test_source_index"],
    "tools/portable-bootstrap-refresh.ps1": ["test_bootstrap_integrity", "test_helper_updates"],
    "tools/player-self-repair.ps1": ["test_repair_safety", "test_helper_updates"],
    "tools/portable-macos-sync.command": ["test_bootstrap_integrity", "test_url_rules", "test_scex_iteration"],
}


def check_py_syntax() -> dict:
    errors = []
    checked = 0
    for folder in (TOOLS, TESTS):
        for path in sorted(folder.glob("*.py")):
            checked += 1
            try:
                py_compile.compile(str(path), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"{path.relative_to(ROOT).as_posix()}: {exc.msg}")
    return {"name": "py_syntax", "ok": not errors, "checked": checked, "errors": errors}


def check_ps_syntax() -> dict:
    ps = os.environ.get("UPDATER_TEST_POWERSHELL") or (shutil.which("powershell.exe") if os.name == "nt" else shutil.which("pwsh"))
    ps_files = sorted(TOOLS.glob("*.ps1"))
    if not ps:
        return {"name": "ps_syntax", "ok": True, "skipped": True, "reason": "PowerShell not available"}
    script = (
        "$files = $env:AGENT_CHECK_PS_FILES | ConvertFrom-Json\n"
        "$errs = @()\n"
        "foreach ($f in $files) {\n"
        "  $tokens = $null; $parseErrors = $null\n"
        "  [Management.Automation.Language.Parser]::ParseFile($f, [ref]$tokens, [ref]$parseErrors) | Out-Null\n"
        "  foreach ($e in $parseErrors) { $errs += ($f + ':' + $e.Extent.StartLineNumber + ' ' + $e.Message) }\n"
        "}\n"
        "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Output $_ }; exit 1 }\n"
    )
    env = dict(os.environ, AGENT_CHECK_PS_FILES=json.dumps([str(p) for p in ps_files]))
    proc = subprocess.run([ps, "-NoProfile", "-Command", script], env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    errors = [line for line in (proc.stdout + "\n" + proc.stderr).splitlines() if line.strip()] if proc.returncode else []
    return {"name": "ps_syntax", "ok": proc.returncode == 0, "checked": len(ps_files), "errors": errors}


def check_line_endings() -> dict:
    errors = []
    checked = 0
    scan_paths = list(ROOT.glob("*.md")) + list((ROOT / "docs").glob("*.md")) + list(TOOLS.iterdir()) + list(TESTS.glob("*.py"))
    for path in sorted(scan_paths):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        rel = path.relative_to(ROOT).as_posix()
        if path.suffix in LF_SUFFIXES:
            checked += 1
            if b"\r\n" in raw:
                errors.append(f"{rel}: expected LF but found CRLF")
        elif path.suffix == ".bat":
            checked += 1
            # Every LF must be preceded by CR
            if b"\n" in raw.replace(b"\r\n", b""):
                errors.append(f"{rel}: expected CRLF for .bat but found bare LF")
    return {"name": "line_endings", "ok": not errors, "checked": checked, "errors": errors}


def check_engine_versions() -> dict:
    spec = importlib.util.spec_from_file_location("ac_bump", TOOLS / "bump-updater-version.py")
    bump = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bump)
    found = bump.copies(TOOLS)
    versions = sorted({v for _t, _b, vs in found.values() for v in vs})
    ok = len(versions) == 1 and all(len(vs) == 1 for _t, _b, vs in found.values())
    return {
        "name": "engine_versions",
        "ok": ok,
        "count": len(found),
        "version": versions[0] if ok else None,
        "errors": [] if ok else [f"mismatched versions: {versions}"],
    }


def check_av_quiet() -> dict:
    errors = []
    for name in CLIENT_PS1_FILES:
        path = TOOLS / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8-sig")
        for idx, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            hit = AV_FORBIDDEN_RE.search(line)
            if hit:
                errors.append(f"tools/{name}:{idx}: forbidden AV-sensitive token {hit.group(0)!r}")
    return {"name": "av_quiet_v1", "ok": not errors, "checked": len(CLIENT_PS1_FILES), "errors": errors}


def check_secret_leaks() -> dict:
    errors = []
    live_token = None
    token_file = ROOT / ".update-server-token"
    if token_file.is_file():
        val = token_file.read_text(encoding="utf-8-sig", errors="ignore").strip()
        if len(val) >= 16:
            live_token = val
    scan_files = list(ROOT.glob("*.md")) + list((ROOT / "docs").glob("*")) + list(TOOLS.iterdir()) + list(TESTS.glob("*.py"))
    checked = 0
    for path in sorted(scan_files):
        if not path.is_file() or path.name == "hosts.local.json" or path.name == "portable-pack.json":
            continue
        checked += 1
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        rel = path.relative_to(ROOT).as_posix()
        if PRIVATE_KEY_RE.search(text):
            errors.append(f"{rel}: contains PEM private key header")
        if live_token and live_token in text:
            errors.append(f"{rel}: contains live .update-server-token value")
    return {"name": "secret_leaks", "ok": not errors, "checked": checked, "errors": errors}


def check_codebase_map() -> dict:
    spec = importlib.util.spec_from_file_location("ac_map", TOOLS / "gen-codebase-map.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rendered = mod.render_markdown(mod.build_data())
    current = mod.OUT_PATH.read_text(encoding="utf-8") if mod.OUT_PATH.is_file() else ""
    ok = current == rendered
    return {
        "name": "codebase_map",
        "ok": ok,
        "errors": [] if ok else ["docs/CODEBASE-MAP.md is out of date; run `python tools/gen-codebase-map.py`"],
    }


def changed_files(base_ref: str = "HEAD") -> list[str]:
    found = set()
    for args in (["diff", "--name-only", base_ref], ["status", "--porcelain"]):
        proc = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            continue
        for line in proc.stdout.splitlines():
            if args[0] == "status":
                line = line[3:].strip()
                if " -> " in line:
                    line = line.split(" -> ", 1)[1]
            if line.strip():
                found.add(line.strip().replace("\\", "/"))
    return sorted(found)


def select_tests_for_files(files: list[str]) -> list[str]:
    selected = []
    for rel in files:
        if rel.startswith("tests/test_") and rel.endswith(".py"):
            mod = Path(rel).stem
            if mod not in selected:
                selected.append(mod)
        for mod in TEST_MAP.get(rel, []):
            if mod not in selected and (TESTS / f"{mod}.py").is_file():
                selected.append(mod)
    return selected


def run_targeted_tests(modules: list[str]) -> dict:
    if not modules:
        return {"ran": [], "ok": True, "durationSeconds": 0.0, "output": "no targeted test modules matched changed files"}
    start = time.monotonic()
    cmd = [sys.executable, "-m", "unittest", *[f"tests.{m}" for m in modules]]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(TESTS) + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    return {
        "ran": modules,
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "durationSeconds": round(time.monotonic() - start, 2),
        "output": (proc.stdout + "\n" + proc.stderr).strip()[-4000:],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fast static guardrails and targeted test runner for agents")
    parser.add_argument("--changed", action="store_true", help="also run targeted unit tests for git-changed files")
    parser.add_argument("--base", default="HEAD", help="git base ref for --changed (e.g. HEAD~1 or origin/scex)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    started = time.monotonic()
    checks = [
        check_py_syntax(),
        check_ps_syntax(),
        check_line_endings(),
        check_engine_versions(),
        check_av_quiet(),
        check_secret_leaks(),
        check_codebase_map(),
    ]
    all_ok = all(c["ok"] for c in checks)
    targeted = None
    if args.changed:
        files = changed_files(args.base)
        mods = select_tests_for_files(files)
        targeted = run_targeted_tests(mods)
        targeted["changedFiles"] = files
        targeted["baseRef"] = args.base
        if not mods:
            targeted["hint"] = "0 targeted tests ran (working tree clean relative to --base; pass --base HEAD~1 to test recent commits)"
        all_ok = all_ok and targeted["ok"]

    result = {
        "ok": all_ok,
        "durationSeconds": round(time.monotonic() - started, 2),
        "checks": checks,
        "targetedTests": targeted,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for c in checks:
            tag = "SKIP" if c.get("skipped") else ("PASS" if c["ok"] else "FAIL")
            extra = f" ({c.get('version')})" if c.get("version") else ""
            print(f"[{tag}] {c['name']}{extra}")
            for err in c.get("errors") or []:
                print(f"  - {err}")
        if targeted is not None:
            tag = "PASS" if targeted["ok"] else "FAIL"
            print(f"[{tag}] targeted_tests ({len(targeted['ran'])} modules in {targeted['durationSeconds']}s): {', '.join(targeted['ran']) or 'none'}")
            if targeted.get("hint"):
                print(f"  [NOTE] {targeted['hint']}")
            if not targeted["ok"]:
                print(targeted["output"])
        print(f"Summary: {'OK' if all_ok else 'FAILED'} in {result['durationSeconds']}s")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
