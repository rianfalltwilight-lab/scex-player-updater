#!/usr/bin/env python3
"""SCEX updater human-friendly operations CLI (SCEX_OPS_V1).

Standard-library-only unified entrypoint for day-to-day server administration:
  status        one-screen overview (repo, published manifest, engine drift, live probe, history)
  snapshot      record a content-addressed rollback snapshot of the published directory
  history       list recorded release snapshots
  retire-scan   detect retired official mods from snapshot history / old manifests
  rollback      atomically roll back the published directory to a recorded snapshot
  adoption      summarise player updater versions from access logs
  events        summarise download errors and slow requests from event logs
  health        run release-updater.py read-only host check (auto-discovers hosts config)
  ui            start the loopback-only local management web UI
"""
import argparse
import collections
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
DEFAULT_PUBLIC = ROOT / "modpack-public" / "portable"
DEFAULT_LOGS = ROOT / "logs" / "update-access"
DEFAULT_HISTORY = ROOT / ".ops-history"
ENGINE_FILES = (
    "player-update-generic.py",
    "player-update-generic.ps1",
    "portable-stage-daemon.py",
    "portable-stage-daemon.ps1",
    "portable-bootstrap-refresh.ps1",
)
MOD_JAR_RE = re.compile(r"^mods/[^/\\]+\.jar$", re.I)
SHA1_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(262144)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(262144)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".ops-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_write_json(path: Path, payload: dict) -> None:
    atomic_write_bytes(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def safe_rel(rel: str) -> str:
    norm = str(rel or "").replace("\\", "/").strip("/")
    if not norm or norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise ValueError(f"Unsafe relative path: {rel}")
    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Unsafe relative path: {rel}")
    return "/".join(parts)


def load_tool_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git_info(repo: Path = ROOT) -> dict:
    def _run(*args):
        res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
        return res.stdout.strip() if res.returncode == 0 else None

    branch = _run("rev-parse", "--abbrev-ref", "HEAD")
    commit = _run("rev-parse", "--short", "HEAD")
    dirty = bool(_run("status", "--porcelain")) if branch is not None else None
    return {"branch": branch, "commit": commit, "dirty": dirty}


def repo_engine_versions(tools_dir: Path = TOOLS) -> dict:
    bump = load_tool_module("scex_ops_bump", "bump-updater-version.py")
    found = {}
    all_versions = set()
    for path, (_text, _bom, versions) in bump.copies(tools_dir).items():
        found[path.name] = versions[0] if len(versions) == 1 else ",".join(versions)
        all_versions.update(versions)
    unique = sorted(all_versions)
    return {
        "consistent": len(unique) == 1 and all("," not in v for v in found.values()),
        "version": unique[0] if len(unique) == 1 else None,
        "files": found,
    }


def engine_drift(public_dir: Path, tools_dir: Path = TOOLS) -> list:
    drift = []
    updater_dir = public_dir / "_updater"
    if not updater_dir.is_dir():
        return drift
    for name in ENGINE_FILES:
        repo_path = tools_dir / name
        pub_path = updater_dir / name
        if not repo_path.is_file() or not pub_path.is_file():
            continue
        # Normalize CRLF/LF comparison for .py while keeping exact check for .ps1
        r_bytes = repo_path.read_bytes()
        p_bytes = pub_path.read_bytes()
        if name.endswith(".py"):
            same = r_bytes.replace(b"\r\n", b"\n") == p_bytes.replace(b"\r\n", b"\n")
        else:
            same = r_bytes == p_bytes
        if not same:
            drift.append({
                "file": name,
                "repoSha256": hashlib.sha256(r_bytes).hexdigest()[:12],
                "publishedSha256": hashlib.sha256(p_bytes).hexdigest()[:12],
            })
    return drift


def fetch_admin_status(admin_url: str, timeout: float = 3.0) -> dict | None:
    if not admin_url:
        return None
    url = admin_url.rstrip("/") + "/status"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc), "url": url}


def read_events(log_dir: Path, days: int = 7, limit: int = 50) -> dict:
    if not log_dir.is_dir():
        return {"days": [], "total": 0, "byKind": {}, "byPath": [], "recent": []}
    files = sorted(p for p in log_dir.iterdir() if re.fullmatch(r"update-events-\d{8}\.log", p.name))
    selected = files[-max(1, days):]
    by_kind = collections.Counter()
    by_path = collections.Counter()
    rows = []
    for path in selected:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) != 7:
                continue
            ts, kind, status, dur, visitor, rel, ua = parts
            by_kind[kind] += 1
            by_path[(kind, status, rel)] += 1
            rows.append({
                "time": ts,
                "kind": kind,
                "status": int(status) if status.isdigit() else status,
                "durationMs": int(dur) if dur.isdigit() else 0,
                "visitor": visitor,
                "path": rel,
                "userAgent": ua,
            })
    top_paths = [
        {"kind": k, "status": s, "path": p, "count": c}
        for (k, s, p), c in by_path.most_common(15)
    ]
    return {
        "days": [p.name[14:22] for p in selected],
        "total": len(rows),
        "byKind": dict(by_kind),
        "byPath": top_paths,
        "recent": rows[-limit:],
    }


def list_snapshots(history_dir: Path) -> list:
    releases_dir = history_dir / "releases"
    if not releases_dir.is_dir():
        return []
    items = []
    for path in sorted(releases_dir.glob("*.json"), reverse=True):
        try:
            data = read_json(path)
            items.append({
                "id": data.get("id") or path.stem,
                "version": data.get("version"),
                "updaterRevision": data.get("updaterRevision"),
                "createdAt": data.get("createdAt"),
                "note": data.get("note") or "",
                "fileCount": len(data.get("files") or []),
                "retiredOfficialModsCount": len((data.get("manifest") or {}).get("cleanup", {}).get("retiredOfficialMods") or []),
                "path": str(path),
            })
        except (OSError, ValueError):
            continue
    return items


def create_snapshot(public_dir: Path, history_dir: Path, note: str = "", allow_corrupted: bool = False) -> dict:
    manifest_path = public_dir / "server-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"发布目录缺少 server-manifest.json：{manifest_path}")
    manifest = read_json(manifest_path)
    version = str(manifest.get("version") or "unknown")
    blobs_dir = history_dir / "blobs"
    releases_dir = history_dir / "releases"
    blobs_dir.mkdir(parents=True, exist_ok=True)
    releases_dir.mkdir(parents=True, exist_ok=True)

    stored_files = []
    corrupted_files = []
    copied_blobs = 0
    for row in manifest.get("files") or []:
        rel = safe_rel(row["path"])
        src = public_dir / Path(*rel.split("/"))
        if not src.is_file():
            if not allow_corrupted:
                raise FileNotFoundError(f"清单引用的发布文件缺失：{src}")
            corrupted_files.append({"path": rel, "reason": "missing"})
            continue
        digest = sha1_file(src)
        expected = str(row.get("sha1") or "").lower()
        if expected and digest != expected:
            if not allow_corrupted:
                raise ValueError(f"发布文件哈希与清单不符：{rel} (actual={digest}, manifest={expected})")
            corrupted_files.append({"path": rel, "reason": "sha1_mismatch", "actual": digest, "expected": expected})
        blob = blobs_dir / digest
        if not blob.is_file():
            atomic_write_bytes(blob, src.read_bytes())
            copied_blobs += 1
        stored_files.append({"path": rel, "sha1": digest, "size": src.stat().st_size})

    now = dt.datetime.now().astimezone()
    snap_id = f"{now.strftime('%Y%m%d-%H%M%S')}-{version}"
    if (releases_dir / f"{snap_id}.json").exists():
        snap_id = f"{now.strftime('%Y%m%d-%H%M%S-%f')}-{version}"

    record = {
        "id": snap_id,
        "version": version,
        "updaterRevision": manifest.get("updaterRevision"),
        "createdAt": now.isoformat(timespec="seconds"),
        "note": note,
        "git": git_info(),
        "manifestSha256": sha256_file(manifest_path),
        "manifest": manifest,
        "files": stored_files,
        "corruptedFiles": corrupted_files,
    }
    atomic_write_json(releases_dir / f"{snap_id}.json", record)
    return {
        "id": snap_id,
        "version": version,
        "fileCount": len(stored_files),
        "corruptedCount": len(corrupted_files),
        "newBlobs": copied_blobs,
        "path": str(releases_dir / f"{snap_id}.json"),
    }


def _manifest_pack_id(manifest: dict) -> str:
    return str(manifest.get("packId") or manifest.get("pack") or manifest.get("name") or "").strip().lower()


def scan_retired_mods(public_dir: Path, history_dir: Path, extra_manifests: list[Path] | None = None, apply: bool = False) -> dict:
    manifest_path = public_dir / "server-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"发布目录缺少 server-manifest.json：{manifest_path}")
    current = read_json(manifest_path)
    current_pack_id = _manifest_pack_id(current)
    current_paths = {safe_rel(row["path"]).lower() for row in (current.get("files") or []) if row.get("path")}
    cleanup = current.setdefault("cleanup", {})
    existing_list = cleanup.get("retiredOfficialMods") or []

    merged = {}
    for row in existing_list:
        rel = safe_rel(row["path"])
        if rel.lower() in current_paths:
            continue
        if MOD_JAR_RE.fullmatch(rel) and SHA1_RE.fullmatch(str(row.get("sha1") or "")) and int(row.get("size") or 0) > 0:
            merged[(rel, str(row["sha1"]).lower())] = {
                "path": rel,
                "sha1": str(row["sha1"]).lower(),
                "size": int(row["size"]),
            }
    before_keys = set(merged.keys())

    sources = []
    skipped_mismatched = []
    releases_dir = history_dir / "releases"
    if releases_dir.is_dir():
        for snap_path in sorted(releases_dir.glob("*.json")):
            try:
                snap = read_json(snap_path)
                old_m = snap.get("manifest")
                if not isinstance(old_m, dict):
                    continue
                old_pack_id = _manifest_pack_id(old_m)
                if current_pack_id and old_pack_id != current_pack_id:
                    skipped_mismatched.append({"source": snap_path.name, "packId": old_pack_id or "<missing>"})
                    continue
                sources.append((snap_path.name, old_m))
            except (OSError, ValueError):
                continue
    for mp in extra_manifests or []:
        if not mp.is_file():
            continue
        old_m = read_json(mp)
        old_pack_id = _manifest_pack_id(old_m)
        if current_pack_id and old_pack_id != current_pack_id:
            raise ValueError(f"历史清单 packId 不匹配或缺失，拒绝扫描：{mp} (expected={current_pack_id}, got={old_pack_id or '<missing>'})")
        sources.append((str(mp), old_m))

    for _label, old_manifest in sources:
        for row in old_manifest.get("files") or []:
            raw_path = str(row.get("path") or "")
            if not MOD_JAR_RE.fullmatch(raw_path):
                continue
            try:
                rel = safe_rel(raw_path)
            except ValueError:
                continue
            if rel.lower() in current_paths:
                continue
            digest = str(row.get("sha1") or "").lower()
            size = int(row.get("size") or 0)
            if not SHA1_RE.fullmatch(digest) or size < 1:
                continue
            merged[(rel, digest)] = {"path": rel, "sha1": digest, "size": size}

    added = [merged[k] for k in sorted(set(merged.keys()) - before_keys)]
    final_list = [merged[k] for k in sorted(merged.keys())]
    snapshot_info = None
    if apply and added:
        snapshot_info = create_snapshot(public_dir, history_dir, note="pre-retire-scan")
        cleanup["retiredOfficialMods"] = final_list
        atomic_write_json(manifest_path, current)
    return {
        "version": current.get("version"),
        "packId": current_pack_id,
        "scannedSources": len(sources),
        "skippedMismatchedPacks": skipped_mismatched,
        "existingCount": len(before_keys),
        "addedCount": len(added),
        "totalCount": len(final_list),
        "added": added,
        "applied": bool(apply and added),
        "preSnapshot": snapshot_info,
    }


def _snapshot_is_healthy(snap: dict) -> bool:
    if snap.get("corruptedFiles"):
        return False
    manifest = snap.get("manifest")
    if not isinstance(manifest, dict):
        return False
    manifest_map = {
        safe_rel(row["path"]): (int(row.get("size") or 0), str(row.get("sha1") or "").lower())
        for row in (manifest.get("files") or [])
        if row.get("path")
    }
    files_map = {
        safe_rel(row["path"]): (int(row.get("size") or 0), str(row.get("sha1") or "").lower())
        for row in (snap.get("files") or [])
        if row.get("path")
    }
    return manifest_map == files_map


def find_snapshot(history_dir: Path, target: str) -> Path:
    releases_dir = history_dir / "releases"
    if not releases_dir.is_dir():
        raise FileNotFoundError(f"未找到发布台账目录：{releases_dir}")
    exact = releases_dir / f"{target}.json"
    if exact.is_file():
        return exact
    matches = []
    for path in sorted(releases_dir.glob("*.json"), reverse=True):
        try:
            data = read_json(path)
        except (OSError, ValueError):
            continue
        if data.get("id") == target:
            return path
        if str(data.get("version")) == target and _snapshot_is_healthy(data):
            matches.append(path)
    if not matches:
        raise FileNotFoundError(f"台账中找不到健康的指定版本或快照 ID：{target}")
    return matches[0]


def rollback_snapshot(public_dir: Path, history_dir: Path, target: str, dry_run: bool = False) -> dict:
    snap_path = find_snapshot(history_dir, target)
    snap = read_json(snap_path)
    if not _snapshot_is_healthy(snap):
        raise ValueError(f"回滚中止：目标快照 {snap.get('id') or snap_path.stem} 包含损坏或与清单不一致的文件，仅可用于排障，不能作为回滚目标。")
    blobs_dir = history_dir / "blobs"
    target_files = {safe_rel(row["path"]): row for row in (snap.get("files") or [])}

    # Verify every required blob exists and matches SHA-1 before touching anything
    for rel, row in target_files.items():
        blob = blobs_dir / str(row["sha1"]).lower()
        if not blob.is_file():
            raise FileNotFoundError(f"回滚中止：缺少内容块 {blob.name} ({rel})")
        actual = sha1_file(blob)
        if actual != str(row["sha1"]).lower():
            raise ValueError(f"回滚中止：内容块校验损坏 {blob.name} ({rel})")

    current_manifest_path = public_dir / "server-manifest.json"
    current_files = {}
    current_version = None
    corrupted_current = []
    if current_manifest_path.is_file():
        try:
            cur = read_json(current_manifest_path)
            current_version = cur.get("version")
            current_files = {safe_rel(row["path"]): row for row in (cur.get("files") or [])}
            for rel, row in sorted(current_files.items()):
                cur_path = public_dir / Path(*rel.split("/"))
                expected = str(row.get("sha1") or "").lower()
                if not cur_path.is_file():
                    corrupted_current.append({"path": rel, "reason": "missing"})
                elif expected and sha1_file(cur_path) != expected:
                    corrupted_current.append({"path": rel, "reason": "sha1_mismatch"})
        except (OSError, ValueError):
            corrupted_current.append({"path": "server-manifest.json", "reason": "invalid_json"})

    to_restore = []
    for rel, row in sorted(target_files.items()):
        dest = public_dir / Path(*rel.split("/"))
        if not dest.is_file() or sha1_file(dest) != str(row["sha1"]).lower():
            to_restore.append(rel)
    to_remove = sorted(set(current_files.keys()) - set(target_files.keys()))

    result = {
        "fromVersion": current_version,
        "toVersion": snap.get("version"),
        "snapshotId": snap.get("id"),
        "dryRun": dry_run,
        "corruptedCurrent": corrupted_current,
        "restoreCount": len(to_restore),
        "removeCount": len(to_remove),
        "restore": to_restore,
        "remove": to_remove,
        "preSnapshot": None,
    }
    if dry_run:
        return result

    if current_manifest_path.is_file():
        try:
            result["preSnapshot"] = create_snapshot(
                public_dir,
                history_dir,
                note=f"pre-rollback-to-{snap.get('version')}",
                allow_corrupted=True,
            )
        except (OSError, ValueError):
            result["preSnapshot"] = None

    for rel in to_restore:
        row = target_files[rel]
        blob = blobs_dir / str(row["sha1"]).lower()
        dest = public_dir / Path(*rel.split("/"))
        atomic_write_bytes(dest, blob.read_bytes())

    # Flip server-manifest.json atomically before removing obsolete files
    atomic_write_json(current_manifest_path, snap["manifest"])

    for rel in to_remove:
        dest = public_dir / Path(*rel.split("/"))
        if dest.is_file():
            dest.unlink()
    return result


def collect_status(public_dir: Path, log_dir: Path, history_dir: Path, admin_url: str = "") -> dict:
    manifest_path = public_dir / "server-manifest.json"
    manifest_summary = None
    if manifest_path.is_file():
        try:
            m = read_json(manifest_path)
            cleanup = m.get("cleanup") or {}
            manifest_summary = {
                "version": m.get("version"),
                "packName": m.get("packName"),
                "updaterRevision": m.get("updaterRevision"),
                "generatedAt": m.get("generatedAt"),
                "fileCount": len(m.get("files") or []),
                "retiredOfficialModsCount": len(cleanup.get("retiredOfficialMods") or []),
            }
        except (OSError, ValueError) as exc:
            manifest_summary = {"error": str(exc)}
    snapshots = list_snapshots(history_dir)
    events = read_events(log_dir, days=7, limit=10)
    return {
        "checkedAt": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo": git_info(),
        "engines": repo_engine_versions(),
        "publicDir": str(public_dir),
        "manifest": manifest_summary,
        "engineDrift": engine_drift(public_dir),
        "liveServer": fetch_admin_status(admin_url) if admin_url else None,
        "historyCount": len(snapshots),
        "latestSnapshot": snapshots[0] if snapshots else None,
        "events7d": {"total": events["total"], "byKind": events["byKind"]},
    }


def resolve_hosts_config(explicit: str | None) -> Path | None:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("SCEX_HOSTS_CONFIG"):
        candidates.append(Path(os.environ["SCEX_HOSTS_CONFIG"]))
    candidates.append(TOOLS / "hosts.local.json")
    for path in candidates:
        if path.is_file():
            return path
    return None


def print_status(info: dict) -> None:
    repo = info["repo"]
    eng = info["engines"]
    m = info["manifest"]
    print("=== SCEX 更新器服务端总览 ===")
    print(f"仓库状态：{repo.get('branch') or '?'} @ {repo.get('commit') or '?'}"
          + ("（有未提交改动）" if repo.get("dirty") else "（工作区干净）"))
    if eng["consistent"]:
        print(f"引擎版本：8 个脚本一致 -> {eng['version']}")
    else:
        print("引擎版本：[警告] 各副本不一致！请运行 tools/bump-updater-version.py --check")
    if m is None:
        print(f"本地发布目录：未发现 server-manifest.json（{info['publicDir']}）")
    elif "error" in m:
        print(f"本地发布目录：[错误] 无法读取清单：{m['error']}")
    else:
        print(f"本地发布清单：{m.get('packName') or ''} v{m.get('version')} | updaterRevision={m.get('updaterRevision') or '-'}")
        print(f"  受管文件：{m.get('fileCount')} 个 | 退役官方模组规则：{m.get('retiredOfficialModsCount')} 条")
    if info["engineDrift"]:
        print(f"引擎漂移：[注意] 本地发布目录与仓库存在 {len(info['engineDrift'])} 个文件差异：")
        for item in info["engineDrift"]:
            print(f"  - {item['file']} (repo={item['repoSha256']} vs published={item['publishedSha256']})")
    else:
        print("引擎漂移：无（本地发布目录与仓库一致，或尚未本地发布）")
    live = info["liveServer"]
    if live is not None:
        if live.get("ok"):
            c = live.get("counters") or {}
            print(f"下载服务在线：PID {live.get('pid')} | 运行 {live.get('uptimeSeconds')}s | "
                  f"请求 {c.get('totalRequests', 0)} / 错误 {c.get('errorCount', 0)} / 慢请求 {c.get('slowCount', 0)}")
        else:
            print(f"下载服务探针：[不可达] {live.get('error')}")
    print(f"发布回滚台账：{info['historyCount']} 份快照"
          + (f"（最新：{info['latestSnapshot']['id']}）" if info["latestSnapshot"] else ""))
    ev = info["events7d"]
    print(f"近 7 天异常/慢请求事件：{ev['total']} 条（{ev['byKind'] or '无'}）")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="SCEX 更新器人类友好运维 CLI")
    parser.add_argument("--public", default=str(DEFAULT_PUBLIC), help="发布目录（默认 modpack-public/portable）")
    parser.add_argument("--logs", default=str(DEFAULT_LOGS), help="访问与事件日志目录（默认 logs/update-access）")
    parser.add_argument("--history", default=str(DEFAULT_HISTORY), help="发布回滚台账目录（默认 .ops-history）")
    parser.add_argument("--admin-url", default=os.environ.get("SCEX_ADMIN_URL", ""), help="下载服务本机探针地址（如 http://127.0.0.1:18089）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="一屏查看仓库、清单、漂移、服务状态与台账")
    p_status.add_argument("--json", action="store_true", help="以 JSON 输出")

    p_snap = sub.add_parser("snapshot", help="为当前发布目录创建内容寻址回滚快照")
    p_snap.add_argument("--note", default="", help="快照备注")

    p_hist = sub.add_parser("history", help="查看发布回滚台账")
    p_hist.add_argument("--json", action="store_true")

    p_retire = sub.add_parser("retire-scan", help="自动从历史快照/旧清单扫描退役官方模组")
    p_retire.add_argument("--from-manifest", action="append", default=[], help="额外纳入比对的旧 server-manifest.json 路径（可多次传入）")
    p_retire.add_argument("--apply", action="store_true", help="将新增退役模组写入当前 server-manifest.json（先自动备份快照）")
    p_retire.add_argument("--json", action="store_true")

    p_rb = sub.add_parser("rollback", help="按台账快照一键回滚发布目录")
    p_rb.add_argument("--to", required=True, help="目标版本号（如 2.27.116）或快照 ID")
    p_rb.add_argument("--dry-run", action="store_true", help="仅预览变更，不改动文件")
    p_rb.add_argument("--json", action="store_true")

    p_adopt = sub.add_parser("adoption", help="查看玩家更新器版本采用分布")
    p_adopt.add_argument("--days", type=int, default=7)

    p_ev = sub.add_parser("events", help="查看近 N 天下载错误与慢请求汇总")
    p_ev.add_argument("--days", type=int, default=7)
    p_ev.add_argument("--limit", type=int, default=30)
    p_ev.add_argument("--json", action="store_true")

    p_health = sub.add_parser("health", help="调用 release-updater.py 对双主机做只读巡检")
    p_health.add_argument("--hosts", default="", help="主机配置文件路径（默认读取 SCEX_HOSTS_CONFIG 或 tools/hosts.local.json）")

    p_ui = sub.add_parser("ui", help="启动本机管理 Web UI（默认仅监听 127.0.0.1）")
    p_ui.add_argument("--port", type=int, default=18099)
    p_ui.add_argument("--bind", default="127.0.0.1")

    args = parser.parse_args(argv)
    public_dir = Path(args.public)
    log_dir = Path(args.logs)
    history_dir = Path(args.history)

    if args.cmd == "status":
        info = collect_status(public_dir, log_dir, history_dir, admin_url=args.admin_url)
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print_status(info)
        return 0

    if args.cmd == "snapshot":
        res = create_snapshot(public_dir, history_dir, note=args.note)
        print(f"已创建快照：{res['id']}（版本 {res['version']}，{res['fileCount']} 个文件，新增 {res['newBlobs']} 个内容块）")
        return 0

    if args.cmd == "history":
        snaps = list_snapshots(history_dir)
        if args.json:
            print(json.dumps(snaps, ensure_ascii=False, indent=2))
            return 0
        if not snaps:
            print("台账为空。运行 `python tools/scex-ops.py snapshot` 可记录当前发布快照。")
            return 0
        for item in snaps:
            note = f" | 备注：{item['note']}" if item["note"] else ""
            print(f"{item['id']}  v{item['version']}  files={item['fileCount']}  retired={item['retiredOfficialModsCount']}  {item['createdAt']}{note}")
        return 0

    if args.cmd == "retire-scan":
        extras = [Path(p) for p in args.from_manifest]
        res = scan_retired_mods(public_dir, history_dir, extra_manifests=extras, apply=args.apply)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        print(f"扫描 {res['scannedSources']} 份历史清单：已有 {res['existingCount']} 条，新发现 {res['addedCount']} 条退役官方模组。")
        for row in res["added"]:
            print(f"  + {row['path']}  ({row['size']} bytes, sha1={row['sha1'][:12]})")
        if res["applied"]:
            print(f"已写入 server-manifest.json（当前共 {res['totalCount']} 条；已自动保存前置快照 {res['preSnapshot']['id']}）。")
        elif res["addedCount"]:
            print("当前为预览模式；确认无误后加 --apply 写入。")
        return 0

    if args.cmd == "rollback":
        res = rollback_snapshot(public_dir, history_dir, args.to, dry_run=args.dry_run)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        prefix = "[预览] " if res["dryRun"] else "[完成] "
        print(f"{prefix}回滚 {res['fromVersion'] or '?'} -> {res['toVersion']}（快照 {res['snapshotId']}）")
        print(f"  恢复/替换文件：{res['restoreCount']} 个 | 清理多余受管文件：{res['removeCount']} 个")
        if res["preSnapshot"]:
            print(f"  回滚前已自动备份为快照：{res['preSnapshot']['id']}")
        return 0

    if args.cmd == "adoption":
        cmd = [sys.executable, str(TOOLS / "update-adoption.py"), "--days", str(args.days), "--folder", str(log_dir), "--public", str(public_dir)]
        return subprocess.run(cmd).returncode

    if args.cmd == "events":
        ev = read_events(log_dir, days=args.days, limit=args.limit)
        if args.json:
            print(json.dumps(ev, ensure_ascii=False, indent=2))
            return 0
        print(f"近 {args.days} 天事件总计：{ev['total']} 条（{ev['byKind'] or '无'}）")
        if ev["byPath"]:
            print("高频路径 Top 15：")
            for row in ev["byPath"]:
                print(f"  [{row['kind']}/{row['status']}] {row['path']} x{row['count']}")
        if ev["recent"]:
            print("最近明细：")
            for row in ev["recent"]:
                print(f"  {row['time']}  {row['kind']}  HTTP {row['status']}  {row['durationMs']}ms  {row['visitor']}  {row['path']}")
        return 0

    if args.cmd == "health":
        cfg = resolve_hosts_config(args.hosts)
        if cfg is None:
            print("未找到主机配置文件。请复制 tools/hosts.example.json 到仓库外或 tools/hosts.local.json，")
            print("然后通过 --hosts <路径> 或环境变量 SCEX_HOSTS_CONFIG 指定。")
            return 2
        cmd = [sys.executable, str(TOOLS / "release-updater.py"), "--config", str(cfg), "health"]
        return subprocess.run(cmd).returncode

    if args.cmd == "ui":
        ui_mod = load_tool_module("scex_ops_web_ui", "ops_web_ui.py")
        return ui_mod.serve_ui(
            public_dir=public_dir,
            log_dir=log_dir,
            history_dir=history_dir,
            admin_url=args.admin_url,
            bind=args.bind,
            port=args.port,
        )

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
