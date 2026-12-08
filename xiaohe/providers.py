"""Text inference via local adapters or one explicitly configured HTTPS gateway."""
import http.client
import ipaddress
import json
import os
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
        self.route_prefix = ""
        self.key = None

    def connection(self, timeout):
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def _request(self, method, route, body=None, timeout=8):
        conn = self.connection(timeout)
        try:
            headers = {"Content-Type": "application/json", "Accept": "application/json"}
            if self.key:
                headers["Authorization"] = "Bearer " + self.key
            conn.request(method, self.route_prefix + route, body=json.dumps(body).encode("utf-8") if body else None, headers=headers)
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
            "options": {"temperature": 0.1, "num_predict": model_limit()},
        }, timeout=60)
        if data.get("done_reason") in {"length","max_tokens"}:
            raise ModelUnavailable("模型已达到输出上限，未交付截断的成果。")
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
            "temperature": 0.1, "max_tokens": model_limit(),
        }, timeout=60)
        choices = data.get("choices")
        if isinstance(choices,list) and choices and isinstance(choices[0],dict) and choices[0].get("finish_reason") in {"length","max_tokens"}:
            raise ModelUnavailable("模型已达到输出上限，未交付截断的成果。")
        msg = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), str):
            raise ModelUnavailable("本地模型未返回文本")
        result = msg["content"].strip()
        if not result or len(result) > 32_000:
            raise ModelUnavailable("本地模型返回空文本或超出限制")
        return result


class StreamInterrupted(ModelUnavailable):
    pass


class GenerationCancelled(RuntimeError):
    pass


def model_limit():
    try:
        return min(32768, max(256, int(os.getenv("XIAOHE_OUTPUT_TOKENS", "4096"))))
    except ValueError:
        return 4096


def stream_chat(provider, model, messages, emit, cancelled, *, recover=True):
    """Stream real content; recover an early EOF once without replaying displayed text."""
    if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", model):
        raise ValueError("模型名称不合法")
    is_ollama = type(provider) is Ollama
    limit = model_limit()
    if is_ollama:
        route = "/api/chat"
        body = {"model": model, "messages": messages, "stream": True,
                "options": {"temperature": 0.1, "num_predict": limit}}
    else:
        route = "/v1/chat/completions"
        body = {"model": model, "messages": messages, "stream": True,
                "temperature": 0.1, "max_tokens": limit}
    # A client can request less reasoning on providers that implement the parameter.
    if isinstance(provider, ConfiguredOpenAI) and "deepseek" in model.casefold() and os.getenv("XIAOHE_LIGHT_REASONING") == "1":
        body["reasoning_effort"] = "low"
    chunks, sent = [], 0
    for attempt in range(2 if recover else 1):
        if cancelled():
            raise GenerationCancelled()
        conn = provider.connection(timeout=75)
        try:
            headers = {"Content-Type": "application/json", "Accept": "application/x-ndjson, text/event-stream, application/json"}
            if getattr(provider, "key", None):
                headers["Authorization"] = "Bearer " + provider.key
            conn.request("POST", provider.route_prefix + route, json.dumps(body).encode("utf-8"), headers)
            resp = conn.getresponse()
            if resp.status != 200:
                if attempt == 0 and resp.status in {400, 422} and "reasoning_effort" in body:
                    error = resp.read(16_384).lower()
                    if b"reasoning_effort" in error:
                        body.pop("reasoning_effort")
                        continue
                raise ModelUnavailable(f"所选模型返回 HTTP {resp.status}")
            if "application/json" in resp.getheader("Content-Type", "").split(";")[0] and not is_ollama:
                raw = resp.read(1_000_001)
                if len(raw) > 1_000_000:
                    raise ValueError("模型响应过大")
                choice = json.loads(raw)["choices"][0]
                content = choice["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    raise ValueError("无正文")
                if cancelled():
                    raise GenerationCancelled()
                emit(content[:100_000])
                if choice.get("finish_reason") in {"length", "max_tokens"}:
                    raise StreamInterrupted("模型已达到输出上限，保留了已收到的内容。")
                return content[:100_000]
            terminal = False
            for _ in range(160_000):
                if cancelled():
                    raise GenerationCancelled()
                line = resp.readline(256_001)
                if not line:
                    break
                if len(line) > 256_000:
                    raise ValueError("模型数据帧过大")
                line = line.strip()
                if not is_ollama:
                    if not line.startswith(b"data:"):
                        continue
                    line = line[5:].strip()
                    if line == b"[DONE]":
                        terminal = True
                        break
                elif not line:
                    continue
                item = json.loads(line)
                if item.get("error"):
                    raise ValueError("模型返回错误")
                if is_ollama:
                    content = item.get("message", {}).get("content", "")
                    finish = item.get("done_reason") if item.get("done") else None
                    terminal = item.get("done") is True
                else:
                    choice = (item.get("choices") or [{}])[0]
                    content = (choice.get("delta") or {}).get("content") or ""
                    finish = choice.get("finish_reason")
                    terminal = finish == "stop"
                if not isinstance(content, str):
                    raise ValueError("模型正文格式错误")
                if content and sent + len(content) > 100_000:
                    raise StreamInterrupted("达到本地显示上限，保留了已收到的内容。")
                if content:
                    chunks.append(content)
                    sent += len(content)
                    emit(content)
                if finish in {"length", "max_tokens"}:
                    raise StreamInterrupted("模型已达到输出上限，保留了已收到的内容。")
                if terminal:
                    break
            if terminal and "".join(chunks).strip():
                return "".join(chunks).strip()
            raise ValueError("连接未正式结束")
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, IndexError):
            if cancelled():
                raise GenerationCancelled() from None
            if chunks and recover:
                # Close the failed stream before reconnecting. Buffer the first
                # recovery response until it can be joined to the visible text.
                conn.close()
                prefix = "".join(chunks)
                extended = messages + [{"role":"assistant","content":prefix[-12000:]},
                    {"role":"user","content":"请从刚才断开的地方继续。只输出后续内容，不要重复前文。"}]
                try:
                    suffix = stream_chat(provider, model, extended, lambda _: None, cancelled, recover=False)
                except ModelUnavailable:
                    suffix = ""
                if suffix:
                    full = suffix.strip()
                    if prefix.strip().endswith(full):
                        full = ""
                    else:
                        for size in range(min(len(prefix),len(full),2048),2,-1):
                            if prefix.endswith(full[:size]):
                                full = full[size:]
                                break
                    if full and len(prefix)+len(full)<=100000:
                        emit(full)
                        return (prefix + full).strip()
                raise StreamInterrupted("模型续接后仍未完整结束；已保留收到的内容，可继续追问。") from None
            if chunks or attempt or not recover:
                raise StreamInterrupted("模型连接未完整结束；已保留收到的内容，可继续追问。") from None
        finally:
            conn.close()
    raise ModelUnavailable("模型未返回正文")


class ConfiguredOpenAI(LlamaCpp):
    """A fixed operator-configured HTTPS gateway; never auto-selected or redirected."""

    def __init__(self, url, key):
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                or parts.query or parts.fragment or parts.path.rstrip("/") not in {"", "/v1"}
                or not key or not key.isascii() or not key.isprintable()):
            raise ValueError("OpenAI 兼容网关须为 HTTPS 根地址或 /v1 地址，并配置密钥")
        self.host = parts.hostname
        self.port = parts.port or 443
        self.key = key
        self.route_prefix = ""
        self.label = "已配置 HTTPS 网关"

    def connection(self, timeout):
        return http.client.HTTPSConnection(self.host, self.port, timeout=timeout)
