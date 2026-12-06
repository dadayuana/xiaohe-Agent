"""Local, text-only model adapter. No browser, shell, or remote fallback."""
import http.client
import ipaddress
import json
import re
from urllib.parse import urlsplit


class ModelUnavailable(RuntimeError):
    """Local inference is not available or returned an invalid payload."""


class Ollama:
    def __init__(self, url: str = "http://127.0.0.1:11434"):
        parts = urlsplit(url)
        host = parts.hostname or ""
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if (parts.scheme != "http" or not loopback or parts.username or
                parts.password or parts.path not in ("", "/") or parts.query or
                parts.fragment):
            raise ValueError("模型地址必须为本机 HTTP 根地址")
        self.host = "127.0.0.1" if host == "localhost" else host
        self.port = parts.port or 11434
        self.label = "Ollama"

    def _request(self, method, route, body=None, timeout=8):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            conn.request(method, route, body=json.dumps(body).encode("utf-8") if body else None,
                         headers={"Content-Type": "application/json", "Accept": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200:  # Never follow an HTTP redirect.
                raise ModelUnavailable(f"本地 {self.label} 返回 HTTP {resp.status}")
            raw = resp.read(1_000_001)
            if len(raw) > 1_000_000:
                raise ModelUnavailable("本地模型响应超出大小限制")
            content = json.loads(raw)
            if not isinstance(content, dict):
                raise ModelUnavailable("本地模型响应格式无效")
            return content
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise ModelUnavailable(f"本地 {self.label} 无法连接或响应无效") from exc
        finally:
            conn.close()

    def models(self):
        result = self._request("GET", "/api/tags").get("models", [])
        return [m["name"] for m in result if isinstance(m, dict) and
                isinstance(m.get("name"), str)] if isinstance(result, list) else []

    def chat(self, model, messages):
        if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", model):
            raise ValueError("本地模型名称不合法")
        data = self._request("POST", "/api/chat", {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.1, "num_predict": 768},
        }, timeout=60)
        msg = data.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), str):
            raise ModelUnavailable("本地模型未返回文本")
        result = msg["content"].strip()
        if not result or len(result) > 32_000:
            raise ModelUnavailable("本地模型返回空文本或超出限制")
        return result


class LlamaCpp(Ollama):
    """Use llama-server’s local OpenAI-compatible API without cloud credentials."""

    def __init__(self, url: str = "http://127.0.0.1:8080"):
        super().__init__(url)
        if urlsplit(url).port is None:
            self.port = 8080
        self.label = "llama.cpp"

    def models(self):
        result = self._request("GET", "/v1/models").get("data", [])
        return [m["id"] for m in result if isinstance(m, dict) and
                isinstance(m.get("id"), str)] if isinstance(result, list) else []

    def chat(self, model, messages):
        if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", model):
            raise ValueError("本地模型名称不合法")
        data = self._request("POST", "/v1/chat/completions", {
            "model": model, "messages": messages, "stream": False,
            "temperature": 0.1, "max_tokens": 768,
        }, timeout=60)
        choices = data.get("choices")
        msg = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), str):
            raise ModelUnavailable("本地模型未返回文本")
        result = msg["content"].strip()
        if not result or len(result) > 32_000:
            raise ModelUnavailable("本地模型返回空文本或超出限制")
        return result
