# 代码符号与不变量地图（自动生成）

> 由 `python tools/gen-codebase-map.py` 自动生成；不要手工编辑。改动大函数位置后重新运行即可刷新行号。

## 1. 双引擎核心功能行号对照

| 功能模块 | Python (`tools/player-update-generic.py`) | PowerShell (`tools/player-update-generic.ps1`) |
| :--- | :--- | :--- |
| URL 排序与公网/局域网回退 | `order_manifest_urls` (L545-L560) | `Get-OrderedManifestUrls` (L290) |
| 清单 ETag/304 缓存与拉取 | `fetch_manifest` (L183-L198) | `Get-CachedManifest` (L517) |
| 官方源直连/代理/自建源回退 | `download_manifest_entry` (L1013-L1045) | `Download-ManifestEntry` (L854) |
| 原子 JSON/UTF-8 写入 | `atomic_json` (L2490-L2504) | `Write-AtomicUtf8` (L1733) |
| options.txt 原子保格式写入 | `set_option_line` (L1115-L1137) | `Set-OptionLine` (L960) |
| options.txt 默认项应用 | `apply_option_defaults` (L1140-L1177) | `Apply-OptionDefaults` (L985) |
| servers.dat 置顶合并 | `merge_preferred_server` (L1589-L1690) | `Merge-PreferredServerList` (L1431) |
| servers.dat 备份与容错应用 | `apply_server_list` (L1693-L1728) | `Apply-ServerList` (L1541) |
| NeoForge client-extra 修复 | `ensure_neoforge_client_extra` (L1329-L1449) | `Ensure-NeoForgeClientExtra` (L1175) |
| 主同步流程（含退役模组清理） | `sync_instance` (L1975-L2483) | - |

## 2. 跨文件契约标记索引（`*_V1` / `*_V2`）

| 标记 | 出现位置（前 8 处） |
| :--- | :--- |
| `ADDRESS_FALLBACK_V1` | `tools/player-update-generic.ps1:1934`, `tools/player-update-generic.ps1:1974`, `tools/player-update-generic.ps1:2272`, `tools/player-update-generic.py:1923`, `tools/player-update-generic.py:1954`, `tools/player-update-generic.py:2030` |
| `ADOPT_SIZE_FILTER_V1` | `tools/player-update-generic.ps1:911`, `tools/player-update-generic.py:1054` |
| `AGENT_CHECK_V1` | `tools/agent-check.py:2` |
| `AGENT_MAP_V1` | `tools/gen-codebase-map.py:2` |
| `AUTO_CLOSE_V1` | `tools/player-update-generic.ps1:1897`, `tools/player-update-generic.py:1877`, `tools/portable-macos-sync.command:478`, `tools/portable-windows-sync.bat:100` |
| `AV_QUIET_V1` | `tools/player-update-generic.ps1:1433`, `tools/player-update-generic.py:1596`, `tests/test_server_list_merge.py:68` |
| `BACKUP_RETENTION_V1` | `tools/player-update-generic.ps1:2201`, `tools/player-update-generic.py:2783` |
| `BUSY_BACKOFF_V1` | `tools/player-update-generic.ps1:786` |
| `CI_GATE_V1` | `tools/release-updater.py:140` |
| `DAEMON_VERIFIED_V1` | `tools/portable-stage-daemon.ps1:525`, `tools/portable-stage-daemon.py:690` |
| `ENGINE_VERSION_V2` | `tools/release-updater.py:29`, `tools/release-updater.py:347`, `tests/test_release_tools.py:341` |
| `FAILURE_HINT_V1` | `tools/player-update-generic.ps1:1998`, `tools/player-update-generic.py:3052` |
| `FILE_LOCK_PREFLIGHT_V1` | `tools/player-update-generic.ps1:646` |
| `HIDE_INTERNAL_V1` | `tools/player-update-generic.ps1:1910`, `tools/player-update-generic.py:1889` |
| `JOURNAL_BATCH_V1` | `tools/player-update-generic.py:2292` |
| `KNOWN_DRIFT_V1` | `tools/release-updater.py:377` |
| `LAN_FALLBACK_V1` | `tools/player-update-generic.ps1:299`, `tools/player-update-generic.py:555`, `tools/portable-bootstrap-refresh.ps1:130` |
| `LOCK_WAIT_V1` | `tools/player-update-generic.ps1:2409`, `tools/player-update-generic.py:2147`, `tools/portable-windows-sync.bat:61` |
| `MAC_PYTHON_V1` | `tools/portable-macos-sync.command:36` |
| `MAC_REPAIR_V1` | `tools/player-update-generic.py:2100`, `tools/portable-macos-repair.command:3`, `tools/portable-macos-sync.command:458`, `tests/test_scex_iteration.py:3` |
| `MANIFEST_CACHE_V1` | `tools/player-self-repair.ps1:96`, `tools/player-update-generic.ps1:438`, `tools/player-update-generic.py:106`, `tools/portable-bootstrap-refresh.ps1:180`, `tools/portable-macos-sync.command:110`, `tools/portable-stage-daemon.ps1:161`, `tools/portable-stage-daemon.ps1:547`, `tools/portable-stage-daemon.py:172` |
| `MTIME_RECORD_V1` | `tools/player-update-generic.ps1:310`, `tests/test_scex_optimizations.py:353` |
| `OFFICIAL_BREAKER_V1` | `tools/player-update-generic.ps1:149`, `tools/player-update-generic.py:46`, `tools/portable-stage-daemon.ps1:611`, `tools/portable-stage-daemon.py:496` |
| `OPS_WEB_UI_V1` | `tools/ops_web_ui.py:2` |
| `PATH_CACHE_V1` | `tools/player-update-generic.ps1:1696`, `tools/player-update-generic.py:265` |
| `PUBLISH_LOCK_V1` | `tools/release-updater.py:256`, `tools/release-updater.py:710` |
| `PUBLISH_PREVIEW_V1` | `tools/portable-publish.ps1:5`, `tools/portable-publish.ps1:1133`, `tests/test_source_index.py:136` |
| `QUIET_CONSOLE_V1` | `tools/player-update-generic.ps1:1849`, `tools/player-update-generic.ps1:1854`, `tools/player-update-generic.py:1829`, `tools/player-update-generic.py:1990`, `tools/portable-bootstrap-refresh.ps1:343`, `tools/portable-macos-sync.command:349` |
| `RELEASE_NOTE_GROUPS_V1` | `tools/player-update-generic.ps1:1874`, `tools/player-update-generic.py:1852`, `tools/release-updater.py:530` |
| `RELEASE_RECEIPT_TEXT_V1` | `tools/release-updater.py:1116` |
| `RELEASE_SPEC_V1` | `tools/release-updater.py:986` |
| `RELEASE_TOOL_V1` | `tools/release-updater.py:2` |
| `REPAIR_INTERACTIVE_V1` | `tools/player-self-repair.ps1:9` |
| `REPAIR_SAFETY_V2` | `tools/player-self-repair.ps1:319`, `tools/portable-windows-repair.ps1:109` |
| `ROOT_DELEGATE_V1` | `tools/player-update-generic.ps1:2155`, `tools/player-update-generic.py:2940`, `tools/portable-macos-sync.command:10`, `tools/portable-windows-sync.bat:41`, `tests/test_scex_iteration.py:1` |
| `ROOT_SLIM_V1` | `tools/portable-bootstrap-refresh.ps1:82`, `tools/portable-macos-sync.command:256`, `tools/portable-publish.ps1:31`, `tools/portable-publish.ps1:644`, `tools/portable-windows-repair.ps1:263`, `tests/test_portable_server.py:316`, `tests/test_source_index.py:122` |
| `SCEX_OPS_V1` | `tools/scex-ops.py:2` |
| `SELF_REFRESH_LOCAL_FIRST_V1` | `tools/portable-bootstrap-refresh.ps1:365`, `tools/portable-macos-sync.command:364` |
| `SERVER_LIST_MERGE_V1` | `tools/player-update-generic.ps1:2720`, `tools/player-update-generic.py:2402`, `tests/test_server_list_merge.py:1` |
| `SERVER_OBSERVABILITY_V1` | `tools/secure-update-server.py:91` |
| `SHORT_PATH_V1` | `tools/player-update-generic.ps1:772`, `tools/player-update-generic.py:246`, `tools/portable-bootstrap-refresh.ps1:44` |
| `STAGE_CLEANUP_V1` | `tools/player-update-generic.ps1:2219`, `tools/player-update-generic.py:2804`, `tests/test_sync_recovery_python.py:286` |
| `STAGE_POLL_V1` | `tools/portable-stage-daemon.ps1:645`, `tools/portable-stage-daemon.py:649`, `tests/test_server_list_merge.py:2` |
| `UPDATE_ADOPTION_V1` | `tools/secure-update-server.py:49`, `tools/update-adoption.py:2`, `tests/test_manifest_cache.py:1` |
| `URL_RULES_V1` | `tools/player-update-generic.ps1:227`, `tools/player-update-generic.ps1:291`, `tools/player-update-generic.py:507`, `tools/player-update-generic.py:546`, `tools/portable-bootstrap-refresh.ps1:95`, `tools/portable-stage-daemon.ps1:111`, `tools/portable-stage-daemon.py:116`, `tools/portable-stage-daemon.py:152` |
| `VERSION_BUMP_V1` | `tools/bump-updater-version.py:2` |
| `WATCH_BANNER_V1` | `tools/portable-stage-daemon.ps1:459`, `tools/portable-stage-daemon.py:846` |
| `WORKER_QUEUE_V1` | `tools/player-update-generic.ps1:2557` |

## 3. `tools/` 文件体量总览

| 文件 | 行数 | 字节 |
| :--- | ---: | ---: |
| `agent-check.py` | 281 | 12311 |
| `bump-updater-version.py` | 128 | 5621 |
| `gen-codebase-map.py` | 158 | 6372 |
| `hosts.example.json` | 40 | 817 |
| `official-source-index.py` | 154 | 6855 |
| `ops_web_ui.py` | 327 | 15896 |
| `player-self-repair.ps1` | 813 | 43636 |
| `player-update-generic.ps1` | 2840 | 163641 |
| `player-update-generic.py` | 3099 | 135942 |
| `portable-bootstrap-refresh.ps1` | 401 | 20295 |
| `portable-client-entry.bat` | 87 | 5176 |
| `portable-macos-repair.command` | 40 | 1642 |
| `portable-macos-sync.command` | 507 | 24665 |
| `portable-pack.example.json` | 46 | 1674 |
| `portable-publish.ps1` | 1209 | 70008 |
| `portable-server.bat` | 14 | 523 |
| `portable-server.sh` | 12 | 402 |
| `portable-stage-daemon.ps1` | 860 | 45230 |
| `portable-stage-daemon.py` | 930 | 38478 |
| `portable-unix-sync.sh` | 14 | 567 |
| `portable-windows-repair.bat` | 18 | 1123 |
| `portable-windows-repair.ps1` | 425 | 22392 |
| `portable-windows-sync.bat` | 113 | 14249 |
| `portable_server.py` | 505 | 25294 |
| `release-updater.py` | 1325 | 84886 |
| `scex-ops.bat` | 4 | 73 |
| `scex-ops.py` | 737 | 31297 |
| `scex-ops.sh` | 4 | 104 |
| `secure-update-server.py` | 630 | 26085 |
| `start-portable-update-server.ps1` | 49 | 2427 |
| `update-adoption.py` | 177 | 8570 |
