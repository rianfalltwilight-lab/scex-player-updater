#!/usr/bin/env python3
"""给 server-manifest.json 签名（Ed25519），让 Rekindle Launcher 能确认清单出自管理员之手。

签名放在清单旁边的 signatures/<清单字节的 SHA-256>.sig：

    {"format": 1, "signatures": [{"key": "<公钥>", "sig": "<签名>"}]}

公钥和签名都是无填充的 base64url；签名的内容是 b"rekindle-pack-manifest-v1\\n" 加上清单的原始字节。
签名文件按清单哈希命名、先于清单写入，玩家（或 CDN 缓存）不会拿到对不上的清单和签名。

用法：
    python manifest_sign.py keygen --out 管理员.key          生成密钥（私钥文件请离线备份，不要发布）
    python manifest_sign.py sign --manifest 发布目录/server-manifest.json --key 管理员.key
    python manifest_sign.py verify --manifest 发布目录/server-manifest.json [--trust 公钥]
    python manifest_sign.py link --url https://…/server-manifest.json --key 管理员.key

换密钥：一段时间内同时用新旧两把签（--key 旧.key --key 新.key），已信任旧钥的实例会顺带学会新钥；
之后只用新钥签即可。

只用标准库：Ed25519 按 RFC 8032 第 6 节的参考实现。签一份清单只要几毫秒，验证同样不需要第三方包。
"""
import argparse
import base64
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

DOMAIN = b'rekindle-pack-manifest-v1\n'
SIGNATURES = 'signatures'
# 新版本发布后，旧清单的签名再留几份，给刚取到旧清单的玩家用。
KEEP = 3

# --- Ed25519（RFC 8032 §6）---
_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _sha512_int(data):
    return int.from_bytes(hashlib.sha512(data).digest(), 'little')


def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    pa = (y1 - x1) * (y2 - x2) % _P
    pb = (y1 + x1) * (y2 + x2) % _P
    pc = t1 * 2 * _D * t2 % _P
    pd = z1 * 2 * z2 % _P
    e, f, g, h = pb - pa, pd - pc, pd + pc, pb + pa
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s, point):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _add(q, point)
        point = _add(point, point)
        s >>= 1
    return q


def _equal(a, b):
    x1, y1, z1, _ = a
    x2, y2, z2, _ = b
    return (x1 * z2 - x2 * z1) % _P == 0 and (y1 * z2 - y2 * z1) % _P == 0


def _recover_x(y, sign):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _compress(point):
    x, y, z, _ = point
    zinv = pow(z, _P - 2, _P)
    x, y = x * zinv % _P, y * zinv % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, 'little')


def _decompress(data):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, 'little')
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _P)


def _expand(seed):
    if len(seed) != 32:
        raise ValueError('Ed25519 私钥必须是 32 字节')
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], 'little')
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(seed):
    a, _ = _expand(seed)
    return _compress(_mul(a, _G))


def sign_bytes(seed, message):
    a, prefix = _expand(seed)
    public = _compress(_mul(a, _G))
    r = _sha512_int(prefix + message) % _Q
    big_r = _compress(_mul(r, _G))
    h = _sha512_int(big_r + public + message) % _Q
    s = (r + h * a) % _Q
    return big_r + int.to_bytes(s, 32, 'little')


def verify_bytes(public, message, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    a = _decompress(public)
    r = _decompress(signature[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(signature[32:], 'little')
    if s >= _Q:
        return False
    h = _sha512_int(signature[:32] + public + message) % _Q
    return _equal(_mul(s, _G), _add(r, _mul(h, a)))


# --- 文件格式 ---

def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def unb64(text):
    text = text.strip().rstrip('=').replace('+', '-').replace('/', '_')
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def read_key(path):
    """读私钥文件：{"format": 1, "seed": …, "key": …}。"""
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    seed = unb64(data['seed'])
    if b64(public_key(seed)) != data.get('key', b64(public_key(seed))):
        raise ValueError('私钥文件损坏：公钥和私钥对不上：' + str(path))
    return seed


def sig_name(manifest_bytes):
    return hashlib.sha256(manifest_bytes).hexdigest() + '.sig'


def signatures_for(manifest_bytes, seeds):
    message = DOMAIN + manifest_bytes
    rows = [{'key': b64(public_key(seed)), 'sig': b64(sign_bytes(seed, message))} for seed in seeds]
    return (json.dumps({'format': 1, 'signatures': rows}, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def signers(manifest_bytes, sig_bytes):
    """签名文件里对这份清单有效的公钥。"""
    try:
        data = json.loads(sig_bytes.decode('utf-8-sig'))
    except ValueError:
        return []
    message = DOMAIN + manifest_bytes
    out = []
    for row in data.get('signatures', []) if isinstance(data, dict) else []:
        try:
            public, sig = unb64(row['key']), unb64(row['sig'])
        except (KeyError, TypeError, ValueError):
            continue
        if verify_bytes(public, message, sig) and b64(public) not in out:
            out.append(b64(public))
    return out


def write_signature(folder, manifest_bytes, seeds):
    """把签名写进 folder/signatures/，返回写好的路径。先写临时文件再改名，读者看不到半个文件。"""
    sig_dir = Path(folder) / SIGNATURES
    sig_dir.mkdir(parents=True, exist_ok=True)
    target = sig_dir / sig_name(manifest_bytes)
    temp = sig_dir / ('.' + target.name + '.' + str(os.getpid()) + '.next')
    temp.write_bytes(signatures_for(manifest_bytes, seeds))
    os.replace(temp, target)
    return target


def prune(folder, keep_names):
    """只留 keep_names 和最近的几份签名，其余删掉。"""
    sig_dir = Path(folder) / SIGNATURES
    if not sig_dir.is_dir():
        return
    olds = sorted((p for p in sig_dir.glob('*.sig') if p.name not in keep_names),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    for path in olds[KEEP:]:
        path.unlink(missing_ok=True)


def sign_manifest(manifest_path, key_paths, manifest_bytes=None):
    """给 manifest_path 处（或即将写到那里的 manifest_bytes）的清单签名。"""
    manifest_path = Path(manifest_path)
    data = manifest_path.read_bytes() if manifest_bytes is None else manifest_bytes
    seeds = [read_key(p) for p in key_paths]
    if not seeds:
        raise ValueError('没有给签名私钥')
    target = write_signature(manifest_path.parent, data, seeds)
    prune(manifest_path.parent, {target.name})
    return target


def link(urls, keys):
    query = ['url=' + quote(u, safe='') for u in urls] + ['key=' + quote(k, safe='') for k in keys]
    return 'rekindle://add?' + '&'.join(query)


def public_of(text):
    """--key 给的是私钥文件就取它的公钥，否则当作公钥本身。"""
    if Path(text).is_file():
        return b64(public_key(read_key(text)))
    raw = unb64(text)
    if len(raw) != 32:
        raise ValueError('不是公钥：' + text)
    return b64(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description='给 server-manifest.json 签名（Rekindle Launcher）')
    sub = parser.add_subparsers(dest='command', required=True)
    keygen = sub.add_parser('keygen', help='生成一把新密钥')
    keygen.add_argument('--out', required=True, type=Path)
    signing = sub.add_parser('sign', help='签名清单，写到 signatures/<哈希>.sig')
    signing.add_argument('--manifest', required=True, type=Path)
    signing.add_argument('--key', required=True, action='append', type=Path)
    verify = sub.add_parser('verify', help='检查清单的签名')
    verify.add_argument('--manifest', required=True, type=Path)
    verify.add_argument('--trust', action='append', default=[], help='要求由这把公钥签名')
    links = sub.add_parser('link', help='生成给玩家点的 rekindle:// 链接')
    links.add_argument('--url', required=True, action='append')
    links.add_argument('--key', action='append', default=[], help='私钥文件或公钥')
    args = parser.parse_args(argv)

    if args.command == 'keygen':
        if args.out.exists():
            parser.error('已存在，不会覆盖：' + str(args.out))
        seed = os.urandom(32)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(args.out), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump({'format': 1, 'seed': b64(seed), 'key': b64(public_key(seed))}, out)
            out.write('\n')
        print('私钥：' + str(args.out) + '（离线备份好，不要放进发布目录，也不要发给任何人）')
        print('公钥：' + b64(public_key(seed)))
        return 0
    if args.command == 'sign':
        target = sign_manifest(args.manifest, args.key)
        print('已签名：' + str(target))
        return 0
    if args.command == 'verify':
        data = args.manifest.read_bytes()
        path = args.manifest.parent / SIGNATURES / sig_name(data)
        found = signers(data, path.read_bytes()) if path.is_file() else []
        trusted = [public_of(k) for k in args.trust]
        print('签名：' + ('、'.join(found) if found else '无'))
        if trusted and not set(found) & set(trusted):
            print('没有受信任公钥的签名', file=sys.stderr)
            return 1
        return 0 if found else 1
    if args.command == 'link':
        print(link(args.url, [public_of(k) for k in args.key]))
        return 0
    return 2


if __name__ == '__main__':
    sys.exit(main())
