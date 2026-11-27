# 更新器服务端日常运维手册

本手册面向人类服主与维护者，总结日常状态检查、发布快照、退役模组自动追踪、一键回滚、排障与本地管理面板的标准用法。所有命令仅依赖 Python 3.10+ 标准库。

---

## 1. 常用命令速查

Windows 可用 `.\tools\scex-ops.bat <命令>`，macOS/Linux 可用 `sh tools/scex-ops.sh <命令>`（等价于 `python tools/scex-ops.py <命令>`）：

| 场景 | 命令 | 说明 |
| :--- | :--- | :--- |
| 一屏总览 | `scex-ops status` | 查看仓库分支/提交、8 份引擎版本一致性、本地发布清单、引擎漂移、下载服务探针、回滚台账与近 7 天异常数 |
| 创建回滚快照 | `scex-ops snapshot --note "发布前"` | 将当前 `modpack-public/portable` 内容寻址备份到 `.ops-history/`（去重存储，支持回滚） |
| 查看发布台账 | `scex-ops history` | 列出全部可回滚的历史快照 |
| 扫描退役模组 | `scex-ops retire-scan` | 对比台账历史清单与当前清单，自动找出已下线的官方 `mods/*.jar`（加 `--apply` 写入 `cleanup.retiredOfficialMods`，加 `--from-manifest <旧清单>` 可纳入历史清单） |
| 一键回滚 | `scex-ops rollback --to <版本号或快照ID> --dry-run` | 先预览将恢复/清理的文件；去掉 `--dry-run` 执行原子回滚（回滚前会自动备份当前状态，回滚本身可逆） |
| 玩家版本分布 | `scex-ops adoption --days 7` | 汇总玩家更新器版本及需要关注的异常访客 |
| 下载错误与慢请求 | `scex-ops events --days 7` | 汇总 `update-events-YYYYMMDD.log` 中的 4xx/5xx 与慢下载 |
| 双主机只读巡检 | `scex-ops health` | 自动查找主机配置并运行 `release-updater.py health` |
| 启动本机管理面板 | `scex-ops ui --port 18099` | 仅监听 `127.0.0.1`，浏览器打开一屏查看状态并操作快照/退役扫描/回滚 |

---

## 2. 下载服务可观测性与本机探针

启动下载服务时增加 `--admin-port 18089`（固定仅监听 `127.0.0.1`，不影响公网令牌端口的安全隔离）：

```sh
python3 tools/secure-update-server.py \
  --directory modpack-public/portable \
  --port 18088 --bind 0.0.0.0 \
  --token "$(cat .update-server-token)" \
  --admin-port 18089 \
  --slow-ms 5000
```

Windows PowerShell 启动脚本同样支持 `-AdminPort 18089`：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\start-portable-update-server.ps1 -Bind 0.0.0.0 -AdminPort 18089
```

启用后：
- 本机探针：`http://127.0.0.1:18089/healthz`（存活）和 `http://127.0.0.1:18089/status`（运行时长、清单摘要、请求/错误/慢请求计数、最近 20 条异常）。
- 结构化事件日志：自动写入 `logs/update-access/update-events-YYYYMMDD.log`（保留 30 天，不落盘原始 IP 与随机 URL 令牌）。
- 设置环境变量 `SCEX_ADMIN_URL=http://127.0.0.1:18089` 后，`scex-ops status` 与 `scex-ops ui` 会自动关联展示实时状态。

---

## 3. 双主机配置约定（不入库）

1. 复制 [tools/hosts.example.json](../tools/hosts.example.json) 到仓库外路径，或保存为 `tools/hosts.local.json`（已被 `.gitignore` 忽略）。
2. 填入实际主/备节点的 SSH 命令、发布根目录、备份目录及令牌文件路径。
3. 可通过环境变量 `SCEX_HOSTS_CONFIG` 指定该文件路径，之后直接运行 `scex-ops health` 即可巡检，无需每次手写 `--config`。

---

## 4. 推荐日常发版与应急回滚 SOP

1. **发布前留底**：运行 `scex-ops snapshot --note "before-vX.Y.Z"`。
2. **执行内容发布**：按常规运行 `portable-publish.ps1`（或通用发布器）。
3. **自动同步退役模组**：如有旧官方模组下线或换名，运行 `scex-ops retire-scan` 预览，确认后 `--apply` 写入清单。
4. **发布后留底与巡检**：运行 `scex-ops snapshot --note "vX.Y.Z"`，再跑 `scex-ops status`（以及双主机 `scex-ops health`）。
5. **应急回滚**：
   - 先执行 `scex-ops rollback --to <上一版本号> --dry-run` 确认变更范围；
   - 确认后去掉 `--dry-run` 执行，回滚前会自动保存 `pre-rollback` 快照。
