import importlib.util
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('manifest_sign', ROOT / 'tools' / 'manifest_sign.py')
ms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ms)


class Ed25519(unittest.TestCase):
    # RFC 8032 §7.1, tests 1 and 2.
    VECTORS = [
        ('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60',
         'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a', '',
         'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b'),
        ('4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb',
         '3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c', '72',
         '92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00'),
    ]

    def test_rfc8032_vectors(self):
        for seed, public, message, signature in self.VECTORS:
            seed, public = bytes.fromhex(seed), bytes.fromhex(public)
            message, signature = bytes.fromhex(message), bytes.fromhex(signature)
            self.assertEqual(ms.public_key(seed), public)
            self.assertEqual(ms.sign_bytes(seed, message), signature)
            self.assertTrue(ms.verify_bytes(public, message, signature))
            self.assertFalse(ms.verify_bytes(public, message + b'x', signature))


class Signing(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.manifest = self.dir / 'server-manifest.json'
        self.manifest.write_bytes(b'{"format": 2, "version": "1", "files": []}\n')

    def key(self, name):
        path = self.dir / name
        self.assertEqual(ms.main(['keygen', '--out', str(path)]), 0)
        return path

    def test_signature_is_named_by_the_manifest_and_only_good_for_it(self):
        old, new = self.key('old.key'), self.key('new.key')
        target = ms.sign_manifest(self.manifest, [old, new])
        data = self.manifest.read_bytes()
        self.assertEqual(target.parent.name, 'signatures')
        self.assertEqual(target.name, ms.sig_name(data))
        found = ms.signers(data, target.read_bytes())
        self.assertEqual(found, [json.loads(p.read_text())['key'] for p in (old, new)])
        self.assertEqual(ms.signers(data + b' ', target.read_bytes()), [])
        self.assertEqual(ms.main(['verify', '--manifest', str(self.manifest), '--trust', str(old)]), 0)
        stranger = self.key('stranger.key')
        self.assertEqual(ms.main(['verify', '--manifest', str(self.manifest), '--trust', str(stranger)]), 1)

    def test_keygen_never_overwrites_and_keeps_the_key_private(self):
        path = self.key('admin.key')
        if os.name == 'posix':
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        with self.assertRaises(SystemExit):
            ms.main(['keygen', '--out', str(path)])

    def test_old_signatures_are_pruned_but_the_newest_kept(self):
        key = self.key('admin.key')
        for version in range(ms.KEEP + 3):
            data = ('{"version": "%d"}\n' % version).encode()
            self.manifest.write_bytes(data)
            target = ms.sign_manifest(self.manifest, [key])
            past = time.time() - 100 + version
            os.utime(target, (past, past))
        names = sorted(p.name for p in (self.dir / 'signatures').glob('*.sig'))
        self.assertEqual(len(names), ms.KEEP + 1)
        self.assertIn(ms.sig_name(self.manifest.read_bytes()), names)

    def test_link_carries_addresses_and_public_key(self):
        key = self.key('admin.key')
        public = json.loads(key.read_text())['key']
        text = ms.link(['https://a.example/t/server-manifest.json'], [ms.public_of(str(key))])
        self.assertEqual(text, 'rekindle://add?url=https%3A%2F%2Fa.example%2Ft%2Fserver-manifest.json&key=' + public)


if __name__ == '__main__':
    unittest.main()
