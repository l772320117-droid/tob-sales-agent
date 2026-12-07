"""可切换的大模型客户端：none / openai_compatible / gemini / claude。

只用标准库 urllib，不依赖任何 SDK。
"""
import json
import os
import re
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


class LLM:
    def __init__(self, cfg):
        c = cfg.get("llm", {})
        self.provider = (c.get("provider") or "none").lower()
        self.model = c.get("model", "")
        self.base_url = (c.get("base_url") or "").rstrip("/")
        env_key = os.environ.get(c.get("api_key_env", "TOB_LLM_API_KEY"), "")
        self.api_key = c.get("api_key") or env_key
        self.key_source = "settings" if c.get("api_key") else ("env" if env_key else "none")
        self.temperature = c.get("temperature", 0.3)
        self.timeout = c.get("timeout", 90)

    @property
    def enabled(self):
        return self.provider != "none" and bool(self.api_key) and bool(self.model)

    def _post(self, url, payload, headers):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **headers},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise LLMError(f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}")
        except (urllib.error.URLError, TimeoutError) as e:
            raise LLMError(f"网络错误: {e}")

    def chat(self, system, user):
        p = self.provider
        if p in ("openai", "openai_compatible", "deepseek", "qwen"):
            base = self.base_url or "https://api.openai.com/v1"
            r = self._post(f"{base}/chat/completions", {
                "model": self.model, "temperature": self.temperature,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            }, {"Authorization": f"Bearer {self.api_key}"})
            return r["choices"][0]["message"]["content"]
        if p == "gemini":
            base = self.base_url or "https://generativelanguage.googleapis.com/v1beta"
            r = self._post(f"{base}/models/{self.model}:generateContent", {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"temperature": self.temperature},
            }, {"x-goog-api-key": self.api_key})
            return "".join(x.get("text", "") for x in r["candidates"][0]["content"]["parts"])
        if p == "claude":
            base = self.base_url or "https://api.anthropic.com/v1"
            r = self._post(f"{base}/messages", {
                "model": self.model, "max_tokens": 4096, "temperature": self.temperature,
                "system": system, "messages": [{"role": "user", "content": user}],
            }, {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"})
            return "".join(b.get("text", "") for b in r["content"] if b.get("type") == "text")
        raise LLMError(f"未知的 provider: {p}")

    def chat_json(self, system, user):
        text = self.chat(system + "\n\n只输出一个 JSON 对象，不要输出任何其他内容。", user)
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise LLMError("模型没有返回 JSON：" + text[:200])
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError as e:
            raise LLMError(f"JSON 解析失败: {e}")
