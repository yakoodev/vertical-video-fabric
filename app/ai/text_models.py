"""Текстовая модель «промпт → JSON» для любого поставщика (отбор моментов по фразам, ``app/ai/sentence_pick.py``).

* ``gemini`` — Gemini generateContent со схемой ответа (``responseSchema``);
* ``artemox`` / ``polza`` — OpenAI-совместимый ``/chat/completions`` в json-режиме;
* ``claude`` — Claude по API-ключу (тот же ключ, что у голосового монтажа: Настройки → Голосовой монтаж);
* ``mock`` — заглушка без сети: берёт самые «разговорные» отрезки (тесты и пробный прогон).

``action`` (ffmpeg) — не языковая модель: для него ``None``, анализ идёт старым путём.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.settings import settings

TEXT_PROVIDERS = ("gemini", "artemox", "polza", "claude", "mock")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_json_text(text: str) -> dict:
    """Текст ответа → объект. Снимает ```json-обёртку и берёт первый {...}; иначе ValueError."""
    raw = _FENCE.sub("", str(text or "").strip())
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("в ответе нет JSON") from None
        try:
            parsed = json.loads(raw[start:end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError(f"битый JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("ответ — не объект JSON")
    return parsed


class GeminiTextModel:
    def __init__(self, model: str, client: Any = None) -> None:
        self.name = f"gemini:{model}"
        self.model = model
        self.client = client

    def complete_json(self, prompt: str, schema: dict) -> dict:
        from app.ai.gemini import GeminiClient, _extract_response_text

        response = (self.client or GeminiClient()).generate_content(self.model, {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json", "responseSchema": schema},
        })
        return parse_json_text(_extract_response_text(response))


class OpenAICompatTextModel:
    """Artemox, Polza и любой другой ``chat_completion(payload) -> dict`` в формате OpenAI."""

    def __init__(self, provider: str, model: str, client: Any) -> None:
        self.name = f"{provider}:{model}"
        self.model = model
        self.client = client

    def complete_json(self, prompt: str, schema: dict) -> dict:
        response = self.client.chat_completion({
            "model": self.model,
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Отвечай только JSON-объектом по описанию в сообщении. Схема: "
                                              + json.dumps(schema, ensure_ascii=False)},
                {"role": "user", "content": prompt},
            ],
        })
        choices = response.get("choices") if isinstance(response, dict) else None
        message = (choices or [{}])[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        return parse_json_text(str(content or ""))


class ClaudeTextModel:
    def __init__(self, key: str, model: str, client: Any = None) -> None:
        self.name = f"claude:{model}"
        self.key = key
        self.model = model
        self.client = client

    def complete_json(self, prompt: str, schema: dict) -> dict:
        client = self.client
        if client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise RuntimeError("в сервисе не установлен пакет anthropic (pip install anthropic)") from exc
            if not self.key:
                raise RuntimeError("не задан ключ Claude API: Настройки → Голосовой монтаж")
            client = anthropic.Anthropic(api_key=self.key)
        response = client.messages.create(
            model=self.model, max_tokens=8000,
            system="Отвечай только JSON-объектом, без пояснений. Схема: " + json.dumps(schema, ensure_ascii=False),
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(getattr(b, "text", "") for b in getattr(response, "content", []) or [])
        return parse_json_text(text)


class MockTextModel:
    """Без сети: по куску берёт самые плотные по словам окна ~30 с, не пересекаясь."""

    name = "mock:sentences"

    def complete_json(self, prompt: str, schema: dict) -> dict:
        lines = re.findall(r"^S(\d+) \[[^\]·]*· ([\d.]+)с\] (.*)$", prompt, re.MULTILINE)
        sentences = [(int(n), float(d), len(t.split())) for n, d, t in lines]
        moments, used = [], set()
        for i in sorted(range(len(sentences)), key=lambda k: -sentences[k][2]):
            j, total, words = i, 0.0, 0
            while j < len(sentences) and total < 30.0:
                total += sentences[j][1]
                words += sentences[j][2]
                j += 1
            span = set(range(i, j))
            if span & used or total < 12.0 or words < 20:
                continue
            used |= span
            moments.append({"from": sentences[i][0], "to": sentences[j - 1][0], "hook": sentences[i][0],
                            "title": f"Момент S{sentences[i][0]}", "why": "плотная речь", "topic": "разговор",
                            "hook_score": 6, "clarity": 6, "payoff": 5, "emotion": 5})
            if len(moments) >= 3:
                break
        return {"moments": moments}


def text_model_for(provider: str, model: str = "", store: Any = None) -> Any | None:
    """Текстовая модель поставщика анализа или None (у него нет текстовой модели — старый путь)."""
    provider = (provider or "").strip().lower()
    if provider == "mock":
        return MockTextModel()
    if provider == "gemini":
        return GeminiTextModel(model or settings.gemini_pick_model)
    if provider == "artemox":
        from app.ai.artemox import ArtemoxClient

        return OpenAICompatTextModel("artemox", model or settings.artemox_video_model, ArtemoxClient())
    if provider == "polza":
        from app.ai.polza import PolzaClient

        return OpenAICompatTextModel("polza", model or settings.polza_video_model, PolzaClient())
    if provider == "claude":
        from app import voice_edit_store as VS

        key = VS.claude_key(store) if store is not None else ""
        return ClaudeTextModel(key, model or VS.DEFAULT_SETTINGS["claude_model"])
    return None
