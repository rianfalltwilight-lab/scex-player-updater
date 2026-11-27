# AGENTS.md — SCEX Player Updater

本文件面向 Coding Agent 与运维 Agent，提供架构边界、跨文件硬性不变量与极速验证入口。改代码前先读完本页。

---

## 1. 架构硬性边界

- **纯标准库**：所有 Python 脚本（`tools/*.py`）仅使用 Python 3.9+/3.10+ 标准库，**禁止引入第三方依赖**。
- **单文件独立分发红线**：玩家端脚本（`player-update-generic.py`、`player-update-generic.ps1`、`portable-stage-daemon.py`、`portable-stage-daemon.ps1`、`portable-bootstrap-refresh.ps1`、`player-self-repair.ps1`、`portable-windows-repair.ps1`、`portable-macos-sync.command`）会被单独分发到玩家 `_updater/` 目录并支持独立自刷新。**严禁将这些客户端脚本拆分为本地多文件 import 模块**。
- **分支语义**：`main` 为通用服主版，`scex` 为 SCEX 怀旧服生产分支。不要在未明确要求时混改两个分支的差异能力。
- **禁止入库的内容**：生产令牌（`.update-server-token`）、真实主机配置（`tools/hosts.local.json`、`tools/portable-pack.json`）、TLS 证书私钥、日志、`.ops-history/`、真实整合包与玩家数据。

---

## 2. 必须遵守的跨文件不变量

| 规则 / 标记 | 约束内容 |
| :--- | :--- |
| **双引擎对称** | 修改同步、校验、保护、退役清理、`options.txt`、`servers.dat` 或 URL 路由逻辑时，必须**同步修改** `tools/player-update-generic.py` 与 `tools/player-update-generic.ps1`（以及必要时的 `portable-stage-daemon.py` / `.ps1` 和 `portable-macos-sync.command`）。 |
| **`ENGINE_VERSION_V2`** | 8 个版本化引擎文件的版本号必须始终一致。发版改版本号必须使用 `python tools/bump-updater-version.py X.Y.Z`，校验用 `--check --json`。 |
| **`AV_QUIET_V1`** | 玩家端 PowerShell 脚本**严禁使用** `FromBase64String`、`GZipStream`、`Invoke-Expression`/`IEX` 等高敏模式（避免触发 Windows Defender / 杀软误报）。 |
| **换行与 BOM（`.gitattributes`）** | `*.py` / `*.sh` / `*.command` / `*.md` / `*.json` 必须为 **LF**；`*.bat` 必须为 **CRLF**；`*.ps1` 保持原文件的 CRLF/BOM，不随意改变换行。 |
| **`URL_RULES_V1`** | 所有入口共享同一地址排序规则（见 `tests/fixtures/url-order-cases.json`）：仅尝试首个公网地址，失败后按序回退显式局域网地址。 |
| **`MANIFEST_CACHE_V1`** | 下载服务支持 `.json` 的 gzip 缓存与 `ETag`/`304`；`test_manifest_cache.py` 校验主引擎与预下载守护进程的副本一致性。 |
| **`SERVER_LIST_MERGE_V1`** | Python 与 PowerShell 合并 `servers.dat` 必须产出**逐字节完全一致**的 NBT；损坏文件必须拒绝写入并保留原文件。 |
| **`ROOT_SLIM_V1` / `ROOT_DELEGATE_V1`** | `portable-publish.ps1` 生成的 `使用说明.txt` 与根入口委托行为受 `tests/test_scex_ux.py` / `tests/test_scex_iteration.py` 精确校验。 |
| **玩家保护与退役清理** | `forceDeleteGlobs` 不得误删玩家 `mods/*`；官方退役模组必须通过 `cleanup.retiredOfficialMods` 按 `(path, size, sha1)` 精确匹配且仅在新文件安装成功后执行备份+删除。 |

---

## 3. 快速验证与代码导航

- **2 秒静态护栏**（每次改完必跑）：
  ```sh
  python tools/agent-check.py --json
  ```
- **根据 `git diff` 自动跑定向测试**（10 秒级反馈）：
  ```sh
  python tools/agent-check.py --changed
  ```
- **更新代码符号地图**（改动大函数结构后运行）：
  ```sh
  python tools/gen-codebase-map.py
  ```
- **全量回归**（收尾前运行，约 2 分钟）：
  ```sh
  python -m unittest discover -s tests -v
  ```
- **权威文档入口**：
  - 双引擎函数行号与标记对照：[docs/CODEBASE-MAP.md](docs/CODEBASE-MAP.md)
  - 清单/配置/状态字段契约：[docs/MANIFEST-SCHEMA.md](docs/MANIFEST-SCHEMA.md)
  - 人类服务端运维手册：[docs/SERVER-OPS-GUIDE.md](docs/SERVER-OPS-GUIDE.md)

---

## 4. 改动文件 → 定向测试映射

| 改动区域 | 优先运行的测试模块 |
| :--- | :--- |
| `player-update-generic.py` / `.ps1`（同步、清理、保护） | `test_updater`, `test_player_preserve_and_retired_mods`, `test_sync_recovery_python`, `test_sync_recovery_powershell`, `test_updater_file_locks` |
| `servers.dat` 合并 / 后台预下载间隔 | `test_server_list_merge`, `test_helper_updates`, `test_powershell_stage_preflight` |
| URL 路由 / 下载源回退 / 并发 | `test_url_rules`, `test_download_sources`, `test_source_index` |
| `secure-update-server.py` / 缓存 / Range / 探针 | `test_transport_ranges`, `test_manifest_cache`, `test_server_maintainability` |
| `scex-ops.py` / `ops_web_ui.py` / `agent-check.py` | `test_server_maintainability`, `test_agent_tooling` |
| `release-updater.py` / `bump-updater-version.py` / `update-adoption.py` | `test_release_tools` |
| 自刷新 / 修复 / BAT / macOS 入口 | `test_bootstrap_integrity`, `test_repair_safety`, `test_scex_iteration`, `test_scex_ux` |
| `portable_server.py` / `portable-publish.ps1` | `test_portable_server`, `test_updater`, `test_scex_ux` |
