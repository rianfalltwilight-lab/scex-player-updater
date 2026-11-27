# 清单、状态与配置字段契约（Schema Reference）

本文档汇总更新器生态中 4 个核心 JSON 文件的权威字段结构，供人类维护者与 Agent 直接查表使用。

---

## 1. `server-manifest.json`（Format 2）

由发布器生成并由 `secure-update-server.py` 分发，客户端双引擎共同消费。

### 顶层字段

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `format` | `int` | 固定为 `2`。 |
| `packId` / `pack` / `name` | `string` | 整合包唯一标识（如 `scex-legacy-genesis`）。 |
| `packName` | `string` | 展示给玩家的整合包名称。 |
| `version` | `string` | 整合包语义版本号 `X.Y.Z`（独立于引擎 `UPDATER_VERSION`）。 |
| `updaterRevision` | `string` | 更新器脚本修订标记（用于标识热修或脚本变更批次）。 |
| `generatedAt` | `string` | ISO-8601 UTC 生成时间。 |
| `updateUrl` | `string` | 权威 `server-manifest.json` 公网 URL（客户端地址自恢复兜底来源之一）。 |
| `minecraftVersion` | `string` | Minecraft 版本（如 `1.21.1`）。 |
| `loader` | `object` | `{"type": "neoforge", "version": "..."}`，用于 NeoForge 资源库修复。 |
| `downloadWorkers` | `int` | 建议并发下载数，范围 `1–8`（默认 `4`）。 |
| `releaseNotes` | `string[]` | 当前版本更新说明条目。 |
| `releaseNoteGroups` | `object[]` | 分组历史说明：`[{"version": "X.Y.Z", "title": "...", "notes": ["..."]}]`。 |
| `preservePlayerCustomizations` | `bool` | 是否启用玩家本地改动/自装内容保护（生产默认 `true`）。 |
| `preserveLocalChangeGlobs` | `string[]` | 保留玩家本地修改的 glob 列表（如 `options.txt`、`config/**`、`saves/**`）。 |
| `preserveLocalDeletionGlobs` | `string[]` | 保留玩家本地主动删除的 glob 列表（`mods/**` 在内时，未改过的退役官包 JAR 仍按状态清理）。 |
| `forceSyncGlobs` | `string[]` | **顶层字段**。无视保留规则、强制以服务端为准覆盖的文件 glob（覆盖前照常备份）。 |
| `forceDeleteGlobs` | `string[]` | **顶层字段**。强制删除匹配的旧文件（2026-11-24 起双引擎自动跳过 `mods/*`，防止误删玩家自装模组）。 |
| `platformExcludeGlobs` | `object` | 按平台排除的文件：`{"mac": [...], "windows": [...], "linux": [...]}`。 |
| `additiveDirs` | `string[]` | 只增不删的玩家目录（如 `resourcepacks`、`shaderpacks`、`saves`）。 |
| `adoptExistingFiles` | `bool` | 首次同步是否接管已存在的同名文件。 |
| `preferredDownloadSources` | `object` | 按相对路径索引的官方源候选（Modrinth / 可选 CurseForge）。 |
| `playerOptions` | `object` | 客户端 `options.txt` 默认项配置：`{"apply": "missing" \| "missing-keys" \| "always", "targets": ["options.txt"], "defaults": {"key": "value"}}`。 |
| `serverList` | `object` | `servers.dat` 合并配置：`{"enabled": bool, "target": "servers.dat", "name": "...", "address": "host:port", "writeIfMissingOnly": bool, "mergePreferred": bool}`。 |
| `launcher` | `object` | 启动器配置项（如 NeoForge 附加参数提示）。 |
| `cleanup` | `object` | 清理策略对象，见下表。 |
| `files` | `object[]` | 受管文件清单：`[{"path": "mods/foo.jar", "size": 12345, "sha1": "<40位小写hex>"}]`。 |

### `cleanup` 子对象

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `removeConnectorCache` | `bool` | 是否清理 Sinytra Connector 缓存。 |
| `disableLauncherRepairIndex` | `bool` | 是否禁用启动器自动修复索引冲突。 |
| `disableDuplicateMods` | `bool` | 是否禁用/提醒重复模组（生产默认视策略设置）。 |
| `retiredOfficialMods` | `object[]` | **精确退役官方模组列表**（2026-11-25 新增）：`[{"path": "mods/<name>.jar", "size": <int >= 1>, "sha1": "<40位hex>"}]`。路径必须严格匹配 `mods/[^/\\]+\.jar`；仅在新文件全部安装成功后，对本地 `(size, sha1)` 完全一致的文件执行备份并删除。 |

---

## 2. `.portable-sync-state.json`（客户端本地状态）

位于玩家实例根目录，记录上次成功同步的受管文件状态：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `packId` | `string` | 整合包 ID。 |
| `version` | `string` | 上次同步成功的清单版本。 |
| `updateUrl` | `string` | 上次成功拉取清单的 URL（用于地址文件过期时的自恢复）。 |
| `files` | `object[]` | 上次同步的受管文件列表（`path`、`size`、`sha1`），用于判断旧官方文件是否退役及是否被玩家改过。 |
| `verified` | `object` | 按小写相对路径索引的 `{size, mtime_ns, sha1}` 快速复检缓存（`MTIME_RECORD_V1`）。 |

---

## 3. `tools/portable-pack.json`（发布器配置，不入库）

参考模板：[tools/portable-pack.example.json](../tools/portable-pack.example.json)。

| 字段 | 说明 |
| :--- | :--- |
| `packId` / `packName` / `version` | 整合包身份与当前版本。 |
| `sourceClient` | 源客户端实例目录（包含 `mods/`、`config/`）。 |
| `publishDir` | 仓库内专用发布子目录（如 `modpack-public/portable`）。 |
| `downloadWorkers` | 写入清单的并发下载数（1–8，默认 4）。 |
| `updaterRevision` | 写入清单的更新器修订标记。 |
| `update` | `{host, port, scheme, bind, tokenFile, certFile, keyFile, pythonExe}`。 |
| `officialSources` | `{enabled, curseforgeKeyFile}`。 |
| `releaseLevel` / `releaseDecision` / `releaseNotesVersion` / `releaseNotes` | 怀旧服版本步幅与更新说明元数据。 |

---

## 4. `hosts.json`（双主机运维配置，不入库）

参考模板：[tools/hosts.example.json](../tools/hosts.example.json)，由 `release-updater.py` 与 `scex-ops.py health` 读取（支持环境变量 `SCEX_HOSTS_CONFIG` 或默认 `tools/hosts.local.json`）。

| 字段 | 说明 |
| :--- | :--- |
| `primary` | 主节点名称。 |
| `order` | 部署顺序数组（如 `["node-secondary", "node-primary"]`）。 |
| `tokenFile` | 仓库外更新服务令牌文件路径。 |
| `backupRoot` | 本地备份根目录。 |
| `verifyUrls` | 公网 HTTP 验收地址列表。 |
| `hosts.<name>` | `{kind: "posix" \| "windows", root, address, python, ssh: [...], scp: [...]}`。 |
