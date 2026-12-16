"""Tests for table_extract/system_certificates.py: https certificates checked by the
operating system, and the message when a certificate is not trusted.

Run with: python -m unittest discover tests
"""

import io
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import requests

from table_extract import system_certificates
from table_extract.server.downloads import DownloadError, FileSpec, fetch
from table_extract.server.hub import HubClient, HubError

REPO = Path(__file__).resolve().parents[1]
# What requests raises behind a proxy that inspects https traffic
UNTRUSTED = requests.exceptions.SSLError(
    "HTTPSConnectionPool(host='github.com', port=443): Max retries exceeded (Caused by SSLError("
    "SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
    "unable to get local issuer certificate (_ssl.c:1085)')))")


class Wanted(unittest.TestCase):
    def wanted(self, platform, flag=None):
        env = {} if flag is None else {system_certificates.ENV: flag}
        with mock.patch.object(sys, "platform", platform), mock.patch.dict(os.environ, env, clear=True):
            return system_certificates.wanted()

    def test_on_by_default_on_windows_and_macos_only(self):
        self.assertTrue(self.wanted("win32"))
        self.assertTrue(self.wanted("darwin"))
        self.assertFalse(self.wanted("linux"))

    def test_the_variable_forces_it(self):
        self.assertTrue(self.wanted("linux", "1"))
        self.assertFalse(self.wanted("win32", "0"))
        self.assertTrue(self.wanted("win32", "unknown"))


class UseSystemCertificates(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(system_certificates, "_active", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_injects_truststore_once(self):
        fake = types.SimpleNamespace(inject_into_ssl=mock.Mock())
        with mock.patch.dict(sys.modules, {"truststore": fake}), \
                mock.patch.object(system_certificates, "wanted", return_value=True):
            self.assertTrue(system_certificates.use_system_certificates())
            self.assertTrue(system_certificates.use_system_certificates())
        fake.inject_into_ssl.assert_called_once_with()

    def test_not_wanted_leaves_ssl_alone(self):
        fake = types.SimpleNamespace(inject_into_ssl=mock.Mock())
        with mock.patch.dict(sys.modules, {"truststore": fake}), \
                mock.patch.object(system_certificates, "wanted", return_value=False):
            self.assertFalse(system_certificates.use_system_certificates())
        fake.inject_into_ssl.assert_not_called()

    def test_a_failure_keeps_the_bundled_authorities_and_says_so(self):
        fake = types.SimpleNamespace(inject_into_ssl=mock.Mock(side_effect=OSError("no Security framework")))
        stderr = io.StringIO()
        with mock.patch.dict(sys.modules, {"truststore": fake}), redirect_stderr(stderr), \
                mock.patch.object(system_certificates, "wanted", return_value=True):
            self.assertFalse(system_certificates.use_system_certificates())
        self.assertIn("no Security framework", stderr.getvalue())

    def test_the_real_truststore_replaces_ssl_contexts(self):
        # In a child: the injection changes the ssl module of the whole process
        code = ("import ssl, truststore\n"
                "from table_extract.system_certificates import use_system_certificates\n"
                "assert use_system_certificates()\n"
                "assert ssl.SSLContext is truststore.SSLContext, ssl.SSLContext\n")
        result = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True,
                                env={**os.environ, system_certificates.ENV: "1"})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_command_line_uses_them_before_anything_else(self):
        from table_extract import __main__ as cli_module
        calls = []
        with mock.patch.object(cli_module, "use_system_certificates", lambda: calls.append("certificates")), \
                mock.patch.object(cli_module, "main", lambda: calls.append("main") or 0):
            self.assertEqual(cli_module.cli(), 0)
        self.assertEqual(calls, ["certificates", "main"])


class UntrustedCertificateMessages(unittest.TestCase):
    def test_a_download_names_the_cause(self):
        session = mock.Mock(get=mock.Mock(side_effect=UNTRUSTED))
        with tempfile.TemporaryDirectory() as tmp:
            spec = FileSpec(url="https://github.com/ggml-org/llama.cpp/releases/download/b1/llama.zip",
                            dest=Path(tmp) / "llama.zip")
            with self.assertRaises(DownloadError) as caught:
                fetch(session, spec, threading.Event(), lambda n: None)
        message = str(caught.exception)
        self.assertIn("certificate of github.com is not trusted", message)
        self.assertIn("inspects https traffic", message)
        self.assertNotIn("_ssl.c", message)

    def test_the_hub_names_the_cause(self):
        session = requests.Session()
        with mock.patch.object(session, "get", side_effect=UNTRUSTED), tempfile.TemporaryDirectory() as tmp:
            hub = HubClient(Path(tmp), session=session)
            with self.assertRaises(HubError) as caught:
                hub._get("/api/models/unsloth/gemma")
        self.assertIn("certificate of huggingface.co is not trusted", str(caught.exception))

    def test_other_connection_errors_keep_their_message(self):
        session = mock.Mock(get=mock.Mock(side_effect=requests.ConnectionError("Name or service not known")))
        with tempfile.TemporaryDirectory() as tmp:
            spec = FileSpec(url="https://github.com/x.zip", dest=Path(tmp) / "x.zip")
            with self.assertRaisesRegex(DownloadError, "Cannot reach github.com: Name or service not known"):
                fetch(session, spec, threading.Event(), lambda n: None)

    def test_recognises_the_errors_of_openssl_and_of_the_system(self):
        self.assertTrue(system_certificates.is_untrusted_certificate(UNTRUSTED))
        # truststore on macOS
        self.assertTrue(system_certificates.is_untrusted_certificate(requests.exceptions.SSLError(
            "HTTPSConnectionPool(host='github.com', port=443): Max retries exceeded with url: / (Caused by "
            "SSLError(SSLCertVerificationError('“Zscaler Root CA” certificate is not trusted')))")))
        self.assertFalse(system_certificates.is_untrusted_certificate(
            requests.ConnectionError("Failed to resolve 'github.com'")))

    def test_says_how_to_turn_them_on_when_they_are_off(self):
        with mock.patch.object(system_certificates, "_active", False):
            self.assertIn(f"{system_certificates.ENV}=1", system_certificates.untrusted_certificate_message("x"))
        with mock.patch.object(system_certificates, "_active", True):
            self.assertNotIn(system_certificates.ENV, system_certificates.untrusted_certificate_message("x"))


if __name__ == "__main__":
    unittest.main()
