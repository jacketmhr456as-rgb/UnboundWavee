"""UnboundWavee test suite — stdlib only, no third-party dependencies.

Run from the repo root:
    python3 -m unittest discover -s tests -v

Covers: personas, crypto (ENC2 + legacy formats), config env fallback,
per-install identity (fresh + legacy volume), site generation for every
persona, the bundle -> hydrate round trip (incl. tamper detection),
shell syntax, and the nginx template render.
"""
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
TESTS = os.path.join(ROOT, "tests")
if TESTS not in sys.path:
    sys.path.insert(0, TESTS)

PY = sys.executable


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


class TestPersonas(unittest.TestCase):
    def test_eight_complete_personas(self):
        from wave.personas import PERSONAS
        self.assertEqual(len(PERSONAS), 8)
        site_keys = {"id", "name", "kind", "color", "accent", "tag", "lead",
                     "features", "plans", "posts", "traffic"}
        traffic_keys = {"xmux", "padding", "heartbeat", "keepalive", "cache",
                        "etag", "size_bias", "transport", "max_conn", "headers"}
        for p in PERSONAS:
            missing = site_keys - set(p)
            self.assertFalse(missing, f"{p.get('id')}: missing {missing}")
            self.assertFalse(traffic_keys - set(p["traffic"]), f"{p['id']}: traffic missing keys")
            self.assertEqual(len(p["features"]), 4, p["id"])
            self.assertEqual(len(p["plans"]), 3, p["id"])
            self.assertGreaterEqual(len(p["posts"]), 2, p["id"])

    def test_pick_wraps_around(self):
        from wave.personas import PERSONAS, pick
        self.assertIs(pick(0), PERSONAS[0])
        self.assertIs(pick(8), PERSONAS[0])
        self.assertIs(pick(99), PERSONAS[99 % 8])

    def test_traffic_of_fills_defaults(self):
        from wave.personas import traffic_of
        t = traffic_of({"id": "x"})
        for k in ("xmux", "padding", "heartbeat", "keepalive", "cache", "etag",
                  "size_bias", "transport", "max_conn", "headers", "tcp_keepalive"):
            self.assertIn(k, t)
        self.assertIn("idle", t["tcp_keepalive"])
        self.assertIn("interval", t["tcp_keepalive"])


class TestCrypto(unittest.TestCase):
    def setUp(self):
        self.key = hashlib.sha256(b"unit-test-key").digest()

    def test_enc2_roundtrip(self):
        from wave.crypto import encrypt, decrypt
        body = encrypt(b"hello platform", self.key)
        self.assertTrue(body.startswith(b"ENC2"))
        self.assertEqual(decrypt(body, self.key), b"hello platform")

    def test_enc2_detects_tampering(self):
        from wave.crypto import encrypt, decrypt
        body = bytearray(encrypt(b"hello platform", self.key))
        body[-40] ^= 0xFF                      # flip one ciphertext byte
        with self.assertRaises(ValueError):
            decrypt(bytes(body), self.key)

    def test_legacy_encs_still_accepted(self):
        from wave.crypto import decrypt, _xor
        nonce = os.urandom(16)
        ct = _xor(b"legacy body", self.key, nonce)
        self.assertEqual(decrypt(b"ENCS" + nonce + ct, self.key), b"legacy body")

    def test_plain_gzip_still_accepted(self):
        from wave.crypto import decrypt
        raw = gzip.compress(b"x" * 100)
        self.assertEqual(decrypt(raw, self.key), raw)

    def test_key_from_env(self):
        from wave.crypto import key_from
        os.environ["BUNDLE_KEY"] = "unit-test-key"
        try:
            self.assertEqual(key_from(env_name="BUNDLE_KEY", key_file="/nonexistent/bundle.key"),
                             hashlib.sha256(b"unit-test-key").digest())
        finally:
            os.environ.pop("BUNDLE_KEY", None)


class TestConfig(unittest.TestCase):
    def test_wave_env_prefers_new_falls_back_to_legacy(self):
        from wave.config import wave_env
        os.environ.pop("WAVE_FALLBACK_TEST", None)
        os.environ["AIZEN_FALLBACK_TEST"] = "legacy-value"
        try:
            self.assertEqual(wave_env("FALLBACK_TEST"), "legacy-value")
            os.environ["WAVE_FALLBACK_TEST"] = "new-value"
            self.assertEqual(wave_env("FALLBACK_TEST"), "new-value")
        finally:
            os.environ.pop("AIZEN_FALLBACK_TEST", None)
            os.environ.pop("WAVE_FALLBACK_TEST", None)
        self.assertEqual(wave_env("FALLBACK_TEST", "d"), "d")


class TestIdentity(unittest.TestCase):
    def test_fresh_identity_exports_and_files(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as r:
            env = dict(os.environ, WAVE_DATA_DIR=d, WAVE_RUN_DIR=r)
            p = run([PY, os.path.join("wave", "identity.py")], cwd=ROOT, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            exports = dict(re.findall(r"export (WAVE_\w+)='?([^'\s]+)'?", p.stdout))
            self.assertRegex(exports["WAVE_PANEL"], r"^/[A-Za-z0-9/_-]{3,120}$")
            self.assertRegex(exports["WAVE_KEY"], r"^[a-f0-9]{32,64}$")
            self.assertIn(exports["WAVE_SITE_NAME"],
                          ["Lumora", "Signalbox", "Solstice", "Orchard", "Northbeam", "Harbor", "Tidepool", "Parcelwave"])
            self.assertTrue(os.path.exists(os.path.join(d, "wave_identity.json")))
            self.assertTrue(os.path.exists(os.path.join(d, "wave_identity.json.bak")))
            self.assertTrue(os.path.exists(os.path.join(r, "identity.json")))

    def test_legacy_volume_keeps_old_paths(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as r:
            legacy = {"version": 1, "panel": "/admin/legacy123", "key": "a" * 48, "site": 1,
                      "legacy": False, "sub": "d/abc123", "tag": "Core",
                      "core": "/cdn/old", "v": "/cdn/old/v", "m": "/cdn/old/m", "t": "/cdn/old/t",
                      "u": "/cdn/old/u", "x": "/cdn/old/x", "s": "/cdn/old/s"}
            with open(os.path.join(d, "aizen.json"), "w") as fh:
                json.dump(legacy, fh)
            env = dict(os.environ, WAVE_DATA_DIR=d, WAVE_RUN_DIR=r)
            p = run([PY, os.path.join("wave", "identity.py")], cwd=ROOT, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("WAVE_PANEL=/admin/legacy123", p.stdout)
            self.assertIn("WAVE_SUB=d/abc123", p.stdout)


class TestSite(unittest.TestCase):
    def test_generates_all_pages_for_every_persona(self):
        from wave.personas import PERSONAS
        with tempfile.TemporaryDirectory() as d:
            for i, p in enumerate(PERSONAS):
                out = os.path.join(d, f"site{i}")
                r = run([PY, os.path.join("wave", "site.py"), out, str(i), f"example{i}.com"], cwd=ROOT)
                self.assertEqual(r.returncode, 0, r.stderr)
                for f in ("index.html", "pricing/index.html", "docs/index.html", "blog/index.html",
                          "about/index.html", "status/index.html", "changelog/index.html",
                          "login/index.html", "signup/index.html", "__wave_404.html", "__wave_50x.html",
                          "assets/site.css", "assets/site.js", "assets/og.svg", "favicon.svg",
                          "favicon.ico", "robots.txt", "sitemap.xml", "site.webmanifest",
                          ".well-known/security.txt"):
                    self.assertTrue(os.path.exists(os.path.join(out, f)), f"{p['id']}: missing {f}")
                with open(os.path.join(out, "index.html")) as fh:
                    self.assertIn(p["name"], fh.read())


class TestBundle(unittest.TestCase):
    def test_bundle_hydrate_roundtrip_matches_sources(self):
        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as rest:
            r = run([PY, os.path.join("tools", "bundle.py"), os.path.join(ROOT, "runtime"), out], cwd=ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            bundle = os.path.join(out, "bundle.dat")
            self.assertTrue(os.path.exists(bundle))
            r = run([PY, os.path.join("tools", "hydrate.py")], cwd=ROOT,
                    env=dict(os.environ, BUNDLE_PATH=bundle, BUNDLE_OUT=rest))
            self.assertEqual(r.returncode, 0, r.stderr)
            for f in ("runtime.json", "anchor.json", "runtime_build.py", "route_sync.py",
                      "watchdog.py", "boot.sh", "nginx.tpl"):
                with open(os.path.join(rest, f), encoding="utf-8") as fh:
                    got = fh.read()
                with open(os.path.join(ROOT, "runtime", f), encoding="utf-8") as fh:
                    want = fh.read()
                self.assertEqual(got, want, f)

    def test_bundle_detects_tampering(self):
        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as rest:
            run([PY, os.path.join("tools", "bundle.py"), os.path.join(ROOT, "runtime"), out], cwd=ROOT)
            bundle = os.path.join(out, "bundle.dat")
            with open(bundle) as fh:
                data = fh.read()
            mid = len(data) // 2
            data = data[:mid] + ("A" if data[mid] != "A" else "B") + data[mid + 1:]
            with open(bundle, "w") as fh:
                fh.write(data)
            r = run([PY, os.path.join("tools", "hydrate.py")], cwd=ROOT,
                    env=dict(os.environ, BUNDLE_PATH=bundle, BUNDLE_OUT=rest))
            self.assertNotEqual(r.returncode, 0)


class TestShellSyntax(unittest.TestCase):
    def test_bash_n(self):
        for f in (os.path.join("runtime", "boot.sh"), "start.sh", "install.sh"):
            r = run(["bash", "-n", os.path.join(ROOT, f)])
            self.assertEqual(r.returncode, 0, f"{f}: {r.stderr}")


class TestNginxRender(unittest.TestCase):
    def test_render_leaves_no_unknown_placeholders(self):
        import render_nginx
        conf = render_nginx.render()
        self.assertNotRegex(conf, r"__[A-Z_]+__")
        for needle in ("map_hash_bucket_size 128", "limit_conn wave_perip", "keepalive_timeout",
                       "cookie_wave_k", "cookie_aizen_k", "/wave-api/", "__wave_404.html",
                       "wave_login", "wave_relay_conn", "window.WAVE_PANEL"):
            self.assertIn(needle, conf)


class TestPersonaOverride(unittest.TestCase):
    def test_env_pins_persona_by_name(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as r:
            env = dict(os.environ, WAVE_DATA_DIR=d, WAVE_RUN_DIR=r, WAVE_PERSONA="chat")
            p = run([PY, os.path.join("wave", "identity.py")], cwd=ROOT, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            exports = dict(re.findall(r"export (WAVE_\w+)='?([^'\s]+)'?", p.stdout))
            self.assertEqual(exports["WAVE_SITE_NAME"], "Signalbox")

    def test_env_pins_persona_by_id(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as r:
            env = dict(os.environ, WAVE_DATA_DIR=d, WAVE_RUN_DIR=r, WAVE_PERSONA="cdn")
            p = run([PY, os.path.join("wave", "identity.py")], cwd=ROOT, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            exports = dict(re.findall(r"export (WAVE_\w+)='?([^'\s]+)'?", p.stdout))
            self.assertEqual(exports["WAVE_SITE_NAME"], "Parcelwave")


class TestSiteTimestamps(unittest.TestCase):
    def test_asset_mtimes_are_deterministic_and_in_the_past(self):
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            for d in (d1, d2):
                r = run([PY, os.path.join("wave", "site.py"), d, "2", "det.example.com"], cwd=ROOT)
                self.assertEqual(r.returncode, 0, r.stderr)
            a = os.path.getmtime(os.path.join(d1, "index.html"))
            b = os.path.getmtime(os.path.join(d2, "index.html"))
            self.assertEqual(a, b)              # same seed -> same stamp across restarts
            self.assertLess(a, time.time())     # and it is in the past, like a real site
            ico = os.path.getmtime(os.path.join(d1, "favicon.ico"))
            self.assertLess(ico, time.time())


if __name__ == "__main__":
    unittest.main(verbosity=2)