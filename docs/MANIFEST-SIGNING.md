# 清单签名（给 Rekindle Launcher）

签名让 Rekindle Launcher 能确认 `server-manifest.json` 真的出自管理员之手。即使更新服务用 HTTP、
或者有人在网络中间动手脚，也换不掉玩家要下载的模组。Python / BAT 更新器不读签名，照常工作。

## 一次性准备

```
python tools/manifest_sign.py keygen --out D:\keys\pack-admin.key
```

- 私钥**不要**放进发布目录或仓库（`*.key` 已在 `.gitignore`），离线备份一份。
- 把私钥路径写进配置：
  - 便携发布（`portable-pack.json`）：`"update": { "signingKeyFiles": ["D:\\keys\\pack-admin.key"] }`
  - 云端发布（`cloud.local.json`）：`"signingKeyFiles": ["D:\\keys\\pack-admin.key"]`

之后每次发布都会自动签名，发布器最后会打印一条玩家链接：

```
rekindle://add?url=…/server-manifest.json&key=<公钥>
```

把这条链接发给 Rekindle Launcher 玩家。点一下就能添加整合包，而且从第一次起就只认你的签名。

## 签名放在哪

`signatures/<清单字节的 SHA-256>.sig`，和清单在同一目录（云端在同一前缀下）。

- 按清单内容命名，并且先于清单写入。玩家和 CDN 缓存永远不会拿到对不上的清单和签名。
- 便携发布会保留最近几份旧签名，给刚好取到旧清单的玩家用。
- 签名文件不进清单的文件列表。

## 换密钥

1. 生成新钥，配置里同时写旧钥和新钥：`"signingKeyFiles": ["旧.key", "新.key"]`。
2. 发布一两个版本。玩家的启动器验证旧钥签名时，会顺带记住新钥。
3. 配置里只留新钥。

私钥丢失的话，玩家只能重新点新链接。可以预先生成一把备用密钥，平时和主钥一起签。

## 检查

```
python tools/manifest_sign.py verify --manifest 发布目录/server-manifest.json --trust <公钥或私钥文件>
python tools/manifest_sign.py link --url https://…/server-manifest.json --key D:\keys\pack-admin.key
```

格式：`{"format": 1, "signatures": [{"key": …, "sig": …}]}`。Ed25519，签名内容是
`rekindle-pack-manifest-v1\n` 加清单原始字节，公钥和签名都是无填充 base64url。
`manifest_sign.py` 只用 Python 标准库。
