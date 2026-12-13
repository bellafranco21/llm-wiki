"""Client for LM Studio (local only). JIT loading with TTL: never pre-loads the model."""
import json
import re
import time
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


class LocalLLM:
    def __init__(self, cfg, progress=print):
        self.url = cfg["lmstudio_url"].rstrip("/")
        if not self.url.startswith(("http://127.0.0.1", "http://localhost")):
            raise LLMError("Per privacy è ammesso solo LM Studio locale (127.0.0.1)")
        self.model = cfg["model"]
        self.ttl = int(cfg.get("model_ttl_seconds", 3600))
        self.timeout = int(cfg.get("timeout_seconds", 600))
        self.progress = progress
        self._announced = False

    def _post(self, payload):
        req = urllib.request.Request(
            self.url + "/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise LLMError(f"LM Studio ha risposto {e.code}: {detail}")
        except (urllib.error.URLError, ConnectionError) as e:
            raise LLMError(f"LM Studio non raggiungibile su {self.url} — è aperto? ({e})")
        except TimeoutError:
            raise LLMError(f"Gemma non ha risposto entro {self.timeout} s")

    def chat(self, system, user, max_tokens=2000):
        if not self._announced:
            self.progress("Caricamento Gemma in corso… (la prima risposta può richiedere ~1 minuto)")
            self._announced = True
        t0 = time.time()
        data = self._post({
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.2,
            "reasoning_effort": "none",       # no hidden reasoning: much faster (same as Funfi)
            "max_tokens": max_tokens,
            "ttl": self.ttl,
            "stream": False,
        })
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            raise LLMError("Risposta di LM Studio non valida")
        out = (data.get("usage") or {}).get("completion_tokens", "?")
        self.progress(f"  Gemma: {time.time() - t0:.0f} s, {out} token")
        return re.sub(r"<think>.*?</think>", "", content or "", flags=re.S).strip()
