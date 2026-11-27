#!/usr/bin/env python3
"""Generate docs/CODEBASE-MAP.md from tools/ and tests/ (AGENT_MAP_V1).

Gives coding agents exact line numbers for key functions in the giant single-file
Python/PowerShell engines and all *_V1/*_V2 invariant markers without reading 6000+ lines.
"""
import argparse
import ast
import collections
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
TESTS = ROOT / "tests"
OUT_PATH = ROOT / "docs" / "CODEBASE-MAP.md"
MARKER_RE = re.compile(r"\b([A-Z]+(?:_[A-Z0-9]+)+_V\d+)\b")

# Key dual-engine responsibilities mapped to Python / PowerShell symbol names
DUAL_ENGINE_KEY_PAIRS = [
    ("URL 排序与公网/局域网回退", "order_manifest_urls", "Get-OrderedManifestUrls"),
    ("清单 ETag/304 缓存与拉取", "fetch_manifest", "Get-CachedManifest"),
    ("官方源直连/代理/自建源回退", "download_manifest_entry", "Download-ManifestEntry"),
    ("原子 JSON/UTF-8 写入", "atomic_json", "Write-AtomicUtf8"),
    ("options.txt 原子保格式写入", "set_option_line", "Set-OptionLine"),
    ("options.txt 默认项应用", "apply_option_defaults", "Apply-OptionDefaults"),
    ("servers.dat 置顶合并", "merge_preferred_server", "Merge-PreferredServerList"),
    ("servers.dat 备份与容错应用", "apply_server_list", "Apply-ServerList"),
    ("NeoForge client-extra 修复", "ensure_neoforge_client_extra", "Ensure-NeoForgeClientExtra"),
    ("主同步流程（含退役模组清理）", "sync_instance", None),
]


def py_symbols(path: Path) -> dict[str, tuple[int, int]]:
    src = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(src, filename=str(path))
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = (node.lineno, node.end_lineno or node.lineno)
    return out


def ps_symbols(path: Path) -> dict[str, int]:
    src = path.read_text(encoding="utf-8-sig")
    out = {}
    for idx, line in enumerate(src.splitlines(), 1):
        m = re.match(r"^\s*function\s+([A-Za-z0-9_-]+)", line)
        if m:
            out[m.group(1)] = idx
    return out


def scan_markers() -> dict[str, list[str]]:
    hits = collections.defaultdict(list)
    for folder in (TOOLS, TESTS):
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.suffix not in (".py", ".ps1", ".bat", ".command", ".sh"):
                continue
            rel = path.relative_to(ROOT).as_posix()
            for idx, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
                for marker in MARKER_RE.findall(line):
                    loc = f"{rel}:{idx}"
                    if len(hits[marker]) < 8 and loc not in hits[marker]:
                        hits[marker].append(loc)
    return dict(sorted(hits.items()))


def build_data() -> dict:
    files = []
    for path in sorted(TOOLS.iterdir()):
        if not path.is_file():
            continue
        lines = len(path.read_text(encoding="utf-8-sig", errors="replace").splitlines())
        files.append({"name": path.name, "lines": lines, "bytes": path.stat().st_size})
    py_map = py_symbols(TOOLS / "player-update-generic.py")
    ps_map = ps_symbols(TOOLS / "player-update-generic.ps1")
    pairs = []
    for label, py_name, ps_name in DUAL_ENGINE_KEY_PAIRS:
        py_span = py_map.get(py_name) if py_name else None
        ps_line = ps_map.get(ps_name) if ps_name else None
        pairs.append({
            "topic": label,
            "python": f"`{py_name}` (L{py_span[0]}-L{py_span[1]})" if py_span else (f"`{py_name}`" if py_name else "-"),
            "powershell": f"`{ps_name}` (L{ps_line})" if ps_line else "-",
        })
    return {
        "files": files,
        "dualEngine": pairs,
        "markers": scan_markers(),
    }


def render_markdown(data: dict) -> str:
    lines = [
        "# 代码符号与不变量地图（自动生成）",
        "",
        "> 由 `python tools/gen-codebase-map.py` 自动生成；不要手工编辑。改动大函数位置后重新运行即可刷新行号。",
        "",
        "## 1. 双引擎核心功能行号对照",
        "",
        "| 功能模块 | Python (`tools/player-update-generic.py`) | PowerShell (`tools/player-update-generic.ps1`) |",
        "| :--- | :--- | :--- |",
    ]
    for row in data["dualEngine"]:
        lines.append(f"| {row['topic']} | {row['python']} | {row['powershell']} |")
    lines += [
        "",
        "## 2. 跨文件契约标记索引（`*_V1` / `*_V2`）",
        "",
        "| 标记 | 出现位置（前 8 处） |",
        "| :--- | :--- |",
    ]
    for marker, locs in data["markers"].items():
        joined = ", ".join(f"`{loc}`" for loc in locs)
        lines.append(f"| `{marker}` | {joined} |")
    lines += [
        "",
        "## 3. `tools/` 文件体量总览",
        "",
        "| 文件 | 行数 | 字节 |",
        "| :--- | ---: | ---: |",
    ]
    for row in data["files"]:
        lines.append(f"| `{row['name']}` | {row['lines']} | {row['bytes']} |")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate or check docs/CODEBASE-MAP.md")
    parser.add_argument("--check", action="store_true", help="exit 1 if docs/CODEBASE-MAP.md is out of date")
    parser.add_argument("--json", action="store_true", help="print structured symbol map as JSON")
    args = parser.parse_args(argv)
    data = build_data()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    rendered = render_markdown(data)
    if args.check:
        current = OUT_PATH.read_text(encoding="utf-8") if OUT_PATH.is_file() else ""
        if current == rendered:
            print("docs/CODEBASE-MAP.md is up to date.")
            return 0
        print("docs/CODEBASE-MAP.md is out of date; run `python tools/gen-codebase-map.py`.")
        return 1
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_bytes(rendered.encode("utf-8"))
    print(f"Updated {OUT_PATH.relative_to(ROOT).as_posix()} ({len(rendered.splitlines())} lines).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
