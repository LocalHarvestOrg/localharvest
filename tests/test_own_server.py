"""Tests for "Use my own model server": the check of a server the user started,
its API key, and the run client finding the model name by itself.

Run with: python -m unittest discover tests

The servers here are fakes on 127.0.0.1, set up per test to behave like
llama-server, vLLM or Ollama.
"""

import json
import os
import tempfile
import threading
import unittest
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

import requests

warnings.filterwarnings("ignore", message=r"Using `httpx` with `starlette\.testclient`")

from fastapi.testclient import TestClient  # noqa: E402

from table_extract.llm import ChatClient  # noqa: E402
from table_extract.server.app import Services, Settings, create_app  # noqa: E402
from table_extract.server.own_server import OwnServer, check  # noqa: E402
from table_extract.server.runs import RunManager  # noqa: E402

TOKEN = "test-token"
PORT = 47999


class FakeServer(ThreadingHTTPServer):
    """An OpenAI-compatible server: which models it lists, whether it needs a key, reads images."""

    daemon_threads = True

    def __init__(self, models: List[str], key: Optional[str] = None, vision: bool = True,
                 props: Optional[Dict[str, Any]] = None, strict_model: bool = False):
        self.models, self.key, self.vision, self.props, self.strict_model = models, key, vision, props, strict_model
        self.requests: List[Dict[str, Any]] = []
        super().__init__(("127.0.0.1", 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1/chat/completions"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status: int, body: Any) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def authorized(self) -> bool:
            key = self.server.key
            if key and self.headers.get("Authorization") != f"Bearer {key}":
                self.reply(401, {"error": {"message": "Invalid API Key"}})
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            if self.path == "/v1/models":
                return self.reply(200, {"data": [{"id": m} for m in self.server.models]})
            if self.path == "/props" and self.server.props is not None:
                return self.reply(200, self.server.props)
            self.reply(404, {"error": {"message": "Not found"}})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            self.server.requests.append({"path": self.path, "body": body,
                                         "authorization": self.headers.get("Authorization")})
            if not self.authorized():
                return
            if self.server.strict_model and body.get("model") not in self.server.models:
                return self.reply(404, {"error": {"message": f"The model `{body.get('model')}` does not exist."}})
            if not self.server.vision:
                return self.reply(500, {"error": {"message": "image input is not supported - hint: if this is "
                                                            "unexpected, you may need to provide the mmproj"}})
            self.reply(200, {"choices": [{"message": {"content": "OK"}, "finish_reason": "length"}],
                             "usage": {"prompt_tokens": 20, "completion_tokens": 1}})


class CheckTest(unittest.TestCase):
    def serve(self, *args, **kwargs) -> FakeServer:
        server = FakeServer(*args, **kwargs)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_finds_the_only_model_and_tests_it_with_an_image(self):
        server = self.serve(["qwen3.5-9b-q8"], props={"total_slots": 2, "build_info": "b11429",
                                                       "default_generation_settings": {"n_ctx": 16384}})
        result = check(server.url, "qwen", None)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual((result["model"], result["vision"], result["n_ctx"], result["slots"]),
                         ("qwen3.5-9b-q8", True, 16384, 2))
        sent = server.requests[-1]["body"]
        self.assertEqual((sent["model"], sent["max_tokens"]), ("qwen3.5-9b-q8", 1))
        self.assertEqual(sent["messages"][0]["content"][1]["type"], "image_url")

    def test_several_models_ask_for_a_choice(self):
        server = self.serve(["llama3", "qwen2.5vl:7b"], strict_model=True)
        result = check(server.url, None, None)
        self.assertFalse(result["ok"])
        self.assertEqual((result["models"], result["model"]), (["llama3", "qwen2.5vl:7b"], None))
        self.assertIn("several models", result["error"])
        self.assertEqual(server.requests, [])  # nothing generated before a choice
        self.assertTrue(check(server.url, "qwen2.5vl:7b", None)["ok"])

    def test_a_server_that_lists_no_model_gets_the_name_given(self):
        server = self.serve([])
        result = check(server.url, "my-model", None)
        self.assertTrue(result["ok"], result["error"])
        self.assertTrue(result["listed"])
        self.assertEqual(server.requests[-1]["body"]["model"], "my-model")

    def test_api_key(self):
        server = self.serve(["m"], key="secret")
        refused = check(server.url, None, None)
        self.assertIn("asks for an API key", refused["error"])
        self.assertFalse(refused["listed"])
        self.assertIn("refused the API key", check(server.url, None, "wrong")["error"])
        result = check(server.url, None, "secret")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(server.requests[-1]["authorization"], "Bearer secret")

    def test_a_model_that_cannot_read_images(self):
        server = self.serve(["text-only"], vision=False)
        result = check(server.url, None, None)
        self.assertEqual((result["ok"], result["vision"]), (False, False))
        self.assertIn("cannot read images", result["error"])

    def test_llama_server_without_projector_is_caught_before_generating(self):
        server = self.serve(["m"], props={"modalities": {"vision": False, "audio": False}})
        result = check(server.url, None, None)
        self.assertEqual(result["vision"], False)
        self.assertEqual(server.requests, [])

    def test_unknown_model(self):
        server = self.serve(["a", "b"], strict_model=True)
        server.models.append("c")
        result = check(server.url, "c", None)
        self.assertTrue(result["ok"])
        server.models.remove("c")
        self.assertIn("several models", check(server.url, "c", None)["error"])

    def test_nothing_listening_and_bad_addresses(self):
        server = self.serve([])
        url = server.url
        server.shutdown()
        server.server_close()
        self.assertIn("Nothing answers", check(url, None, None)["error"])
        self.assertIn("/v1/chat/completions", check("http://localhost:8000", None, None)["error"])

    def test_a_server_on_another_computer_needs_agreement(self):
        # Nothing is sent to it, not even the request for its models, until the user agrees
        with mock.patch("requests.Session.get") as get:
            result = check("http://192.0.2.1:4000/v1/chat/completions", None, "key")
        get.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertIn("another computer", result["error"])
        self.assertIn("not an http(s) URL", check("ftp://192.0.2.1/v1/chat/completions", None, None, allowed_host="192.0.2.1")["error"])

    def test_a_server_on_another_computer_once_agreed(self):
        # The fake server is on this computer: pretend it is not
        server = self.serve(["qwen3-vl-8b"], key="k")
        with mock.patch("table_extract.server.own_server.LOCAL_HOSTS", set()):
            self.assertIn("another computer", check(server.url, None, "k")["error"])
            result = check(server.url, None, "k", allowed_host="127.0.0.1")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["model"], "qwen3-vl-8b")

    def test_the_agreement_is_for_one_computer(self):
        # Agreed for one host, the address now points to another: nothing is sent, the key neither
        with mock.patch("requests.Session.get") as get:
            result = check("http://192.0.2.2:4000/v1/chat/completions", None, "key", allowed_host="192.0.2.1")
            self.assertIn("another computer", result["error"])
            self.assertIn("another computer", check("http://gpu.internal.evil.example/v1/chat/completions", None, "key",
                                                    allowed_host="gpu.internal")["error"])
        get.assert_not_called()
        # The same host in another case or port, or an IPv6 address with or without brackets, is the same computer
        with mock.patch("requests.Session.get", side_effect=requests.ConnectionError()) as get:
            check("http://GPU.internal:9000/v1/chat/completions", None, None, allowed_host="gpu.internal")
            check("http://[fd00::1]:4000/v1/chat/completions", None, None, allowed_host="[FD00::1]")
        self.assertEqual(get.call_count, 2)

    def test_another_computer_that_does_not_answer_points_at_the_network(self):
        server = self.serve([])
        url = server.url
        server.shutdown()
        server.server_close()
        with mock.patch("table_extract.server.own_server.LOCAL_HOSTS", set()), \
                mock.patch("table_extract.server.own_server.is_loopback", return_value=False):
            self.assertIn("VPN", check(url, None, None, allowed_host="127.0.0.1")["error"])

    def test_an_untrusted_certificate_is_named(self):
        with mock.patch("requests.Session.get", side_effect=requests.exceptions.SSLError("self-signed")):
            result = check("https://gpu.internal:4000/v1/chat/completions", None, None, allowed_host="gpu.internal")
            self.assertIn("certificate is not trusted", result["error"])
            with self.assertRaisesRegex(RuntimeError, "certificate"):
                ChatClient("https://gpu.internal:4000/v1/chat/completions", "m").check()


class RunClientTest(unittest.TestCase):
    """The run's own check: an empty model name becomes the one the server serves."""

    def serve(self, *args, **kwargs) -> FakeServer:
        server = FakeServer(*args, **kwargs)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_empty_model_name_uses_the_served_one(self):
        client = ChatClient(self.serve(["served"]).url, "")
        client.check()
        self.assertEqual(client.model, "served")

    def test_empty_model_name_with_several_models_fails(self):
        with self.assertRaisesRegex(RuntimeError, "several models"):
            ChatClient(self.serve(["a", "b"]).url, "").check()

    def test_given_model_name_is_kept(self):
        client = ChatClient(self.serve(["served"]).url, "other")
        client.check()
        self.assertEqual(client.model, "other")

    def test_missing_key_is_named(self):
        with self.assertRaisesRegex(RuntimeError, "asks for an API key"):
            ChatClient(self.serve(["m"], key="k").url, "").check()
        with self.assertRaisesRegex(RuntimeError, "refused the API key"):
            ChatClient(self.serve(["m"], key="k").url, "", api_key="wrong").check()


class EndpointsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        settings = Settings(token=TOKEN, port=PORT, data_dir=self.data)
        self.app = create_app(settings, RunManager(), Services.create(settings))
        self.client = TestClient(self.app, base_url=f"http://127.0.0.1:{PORT}",
                                 headers={"Authorization": f"Bearer {TOKEN}"})

    def test_key_is_kept_but_never_sent_back(self):
        self.assertEqual(self.client.get("/own-server").json(), {"api_key_set": False})
        response = self.client.put("/own-server/key", json={"api_key": "  secret  "})
        self.assertEqual(response.json(), {"api_key_set": True})
        self.assertNotIn("secret", response.text + self.client.get("/own-server").text)
        self.assertEqual(OwnServer(self.data).api_key(), "secret")
        if os.name == "posix":
            self.assertEqual((self.data / "own_server.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.client.put("/own-server/key", json={"api_key": None}).json(), {"api_key_set": False})
        self.assertFalse((self.data / "own_server.json").exists())

    def test_check_uses_the_kept_key(self):
        server = FakeServer(["m"], key="secret")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertFalse(self.client.post("/own-server/check", json={"url": server.url}).json()["ok"])
        self.client.put("/own-server/key", json={"api_key": "secret"})
        result = self.client.post("/own-server/check", json={"url": server.url, "model": ""}).json()
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["model"], "m")

    def test_check_reaches_another_computer_only_when_agreed(self):
        url = "http://192.0.2.1:4000/v1/chat/completions"
        with mock.patch("table_extract.server.app.check_own_server", wraps=lambda *a, **k: {"ok": False, **k}) as checked:
            self.client.post("/own-server/check", json={"url": url})
            self.assertIsNone(checked.call_args.kwargs["allowed_host"])
            self.client.post("/own-server/check", json={"url": url, "allowed_host": "192.0.2.1"})
            self.assertEqual(checked.call_args.kwargs["allowed_host"], "192.0.2.1")

    def test_runs_on_the_users_server_get_its_key(self):
        from table_extract.config import RunConfig
        self.client.put("/own-server/key", json={"api_key": "secret"})
        config = RunConfig(inputs=[Path("a.pdf")], output_dir=Path("out"),
                           server={"url": "http://localhost:9/v1/chat/completions", "model": ""})
        self.assertEqual(self.app.state.manager.extra_env(config), {"TABLE_EXTRACT_API_KEY": "secret"})
        self.client.put("/own-server/key", json={"api_key": ""})
        self.assertEqual(self.app.state.manager.extra_env(config), {})


if __name__ == "__main__":
    unittest.main()
