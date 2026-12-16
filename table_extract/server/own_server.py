"""A model server the user started themselves ("Use my own model server" in Settings).

check() tells the app, before any run, what is at the address the user typed:
whether something answers, whether it accepts the API key, which models it
serves (so nobody has to type a model name), and whether that model reads
images, with one request of a single token on a tiny picture.

The API key, if the server needs one, is kept by the sidecar in
<data>/own_server.json, readable by this user only, and never returned to the
app. Runs that use that server get it through TABLE_EXTRACT_API_KEY, never in
run.json; runs that use the app's own llama-server get that server's key.

A server on another computer (a GPU machine on a VPN, say) is checked only once
the user agreed to send it the pages (allowed_host, that very host), as runs only use it then.
"""

import base64
import io
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests
from PIL import Image

from ..config import LOCAL_HOSTS, _check_local, normalize_host
from ..llm import ChatClient, is_loopback, page_content
from .storage import read_json, write_json

FILE = "own_server.json"
LIST_TIMEOUT = 5.0  # seconds for /v1/models
# A server may load the model on its first request (Ollama, LM Studio, llama-swap)
ANSWER_TIMEOUT = 180.0
# Words in a server's refusal of an image: llama.cpp without --mmproj, vLLM with a text-only model
IMAGE_WORDS = ("image", "multimodal", "vision", "mmproj", "modalit")
REMOTE_REFUSED = ("This server is on another computer. Confirm that the pages may be sent to it, "
                  "or use a server on this computer.")
# requests trusts the public certificate authorities it ships with (certifi), not the system's
UNTRUSTED_CERTIFICATE = ("The server's https certificate is not trusted: it is self-signed or from a private "
                         "authority. Use its http:// address over your private network (VPN), or give the server "
                         "a certificate from a public authority.")


def _tiny_png() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _server_message(response: requests.Response) -> str:
    """The error text a server gives, from OpenAI-style JSON or plain text, shortened."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:300]
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        error = error.get("message")
    if not error and isinstance(body, dict):
        error = body.get("message") or body.get("detail")
    return str(error or body)[:300]


class OwnServer:
    def __init__(self, root: Path):
        self.path = Path(root) / FILE

    def api_key(self) -> Optional[str]:
        data = read_json(self.path, {})
        key = data.get("api_key") if isinstance(data, dict) else None
        return key if isinstance(key, str) and key else None

    def set_api_key(self, key: Optional[str]) -> None:
        key = (key or "").strip()
        if not key:
            self.path.unlink(missing_ok=True)
            return
        write_json(self.path, {"api_key": key})
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass  # Windows: the per-user data folder already keeps other users out

    def status(self) -> Dict[str, Any]:
        return {"api_key_set": self.api_key() is not None}


def check(url: str, model: Optional[str], api_key: Optional[str], app_server: bool = False,
          allowed_host: Optional[str] = None) -> Dict[str, Any]:
    """What the server at url serves, and whether a run can use it.

    "ok" is true when it answered a request with an image. "listed" is true once
    it answered GET /v1/models, which may list no model. "model" is the model
    to use: the one asked for if the server lists it, else the only one it lists.
    "vision" is None when that could not be tested. app_server: url is the
    llama-server the app started itself, which is not the user's. allowed_host:
    the server on another computer the user agreed to send pages to, by host.
    """
    result: Dict[str, Any] = {"ok": False, "error": None, "url": url, "listed": False, "models": [], "model": model or None,
                              "vision": None, "n_ctx": None, "slots": None, "build": None}
    try:
        # Only whether it is an address here; where it is comes next
        _check_local(url, allowed_host=urlparse(url).hostname)
    except ValueError as e:
        result["error"] = str(e)
        return result
    host = normalize_host(urlparse(url).hostname)
    if host not in LOCAL_HOSTS and host != normalize_host(allowed_host):
        result["error"] = REMOTE_REFUSED
        return result
    if app_server:
        result["error"] = ("This is the address of the model the app runs itself. Enter the address "
                           "of the server you started.")
        return result
    if "/v1/" not in url:
        result["error"] = "The address should end in /v1/chat/completions, e.g. http://localhost:8000/v1/chat/completions."
        return result

    client = ChatClient(url, model or "", api_key)
    try:
        response = client.session.get(f"{client.base_url}/v1/models", timeout=LIST_TIMEOUT)
    except requests.exceptions.SSLError:
        result["error"] = UNTRUSTED_CERTIFICATE
        return result
    except requests.RequestException:
        result["error"] = (f"Nothing answers at {client.base_url}. Start the server, or check the address and the port."
                           if is_loopback(url) else
                           f"Nothing answers at {client.base_url}. Check the address and the port, and that this "
                           "computer is connected to the network the server is on (VPN).")
        return result
    if response.status_code in (401, 403):
        result["error"] = ("The server refused the API key." if api_key
                           else "The server asks for an API key. Enter it in the API key field.")
        return result
    if not response.ok:
        result["error"] = (f"The server answered {response.status_code} to /v1/models: it does not look "
                           "like an OpenAI-compatible server (llama.cpp, vLLM, Ollama, LM Studio).")
        return result
    try:
        listed = response.json().get("data") or []
    except (ValueError, AttributeError):
        listed = []
    ids: List[str] = [m["id"] for m in listed if isinstance(m, dict) and isinstance(m.get("id"), str)]
    result.update({"listed": True, "models": ids})

    if model and model in ids:
        chosen = model
    elif len(ids) == 1:
        chosen = ids[0]
    elif ids:
        result["model"] = None
        result["error"] = "The server serves several models. Pick the one that reads the pages."
        return result
    else:
        chosen = model or ""  # it lists none (some servers do not); send what was asked for
    result["model"] = chosen or None
    client.model = chosen

    info = client.server_info()
    result.update({k: info.get(k) for k in ("n_ctx", "slots", "build")})
    props_vision = _props_vision(client)
    if props_vision is False:
        result["vision"] = False
        result["error"] = _no_vision(chosen)
        return result

    payload = {"model": chosen, "max_tokens": 1,
               "messages": [{"role": "user", "content": page_content("Reply with OK.", _tiny_png())}]}
    try:
        answer = client.session.post(url, json=payload, timeout=(LIST_TIMEOUT, ANSWER_TIMEOUT))
    except requests.Timeout:
        result["error"] = f"The server took more than {ANSWER_TIMEOUT:.0f} seconds to answer a one-word request."
        return result
    except requests.RequestException as e:
        result["error"] = f"The test request failed: {e}"
        return result
    if answer.ok:
        result.update({"ok": True, "vision": True})
        return result

    text = _server_message(answer)
    lowered = text.lower()
    if answer.status_code in (401, 403):
        result["error"] = ("The server refused the API key." if api_key
                           else "The server asks for an API key. Enter it in the API key field.")
    elif answer.status_code == 404 and "model" in lowered:
        result["error"] = f"The server does not know the model “{chosen}”. Pick one it serves."
    elif any(word in lowered for word in IMAGE_WORDS):
        result["vision"] = False
        result["error"] = _no_vision(chosen)
    else:
        result["error"] = f"The server refused a test request ({answer.status_code}): {text}"
    return result


def _props_vision(client: ChatClient) -> Optional[bool]:
    """llama-server says in /props whether it was started with a vision projector."""
    try:
        response = client.session.get(f"{client.base_url}/props", timeout=LIST_TIMEOUT)
        modalities = response.json().get("modalities") if response.ok else None
    except (requests.RequestException, ValueError, AttributeError):
        return None
    if isinstance(modalities, dict) and "vision" in modalities:
        return bool(modalities["vision"])
    return None


def _no_vision(model: str) -> str:
    name = f"“{model}”" if model else "This model"
    return (f"{name} cannot read images, and the app sends each page as an image. Use a vision model; "
            "with llama.cpp, start llama-server with the model's --mmproj file.")
