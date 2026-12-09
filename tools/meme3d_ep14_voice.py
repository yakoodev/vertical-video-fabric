"""Мем-серия 14 «Меня тупят» — синтез голосов (платно, Polza ElevenLabs, кэш проб).

    python tools/meme3d_ep14_voice.py D:/vvf-offload/memes/ep14/work            # юзер (короткая проба), потом Клод
    python tools/meme3d_ep14_voice.py D:/vvf-offload/memes/ep14/work --only u1  # одна проба

Голоса — как в сериях 8–13: Клод — callum одной пробой (deadpan ровный), юзер — liam. Числа и латиница — словами и
кириллицей («два плюс два», «пять»), мат звучит (в субтитрах — со звёздочкой). language_code ru задаёт PolzaTTS.
Ошибка/таймаут — без повторов вслепую: печатаем баланс и выходим (повтор — руками, после сверки /balance).
Кэш по файлу; траты пишутся в spend.log рядом с роликом.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

CLAUDE_VOICE = "callum"
USER_VOICE = "liam"
T1 = f"take1_{CLAUDE_VOICE}.mp3"

# Монолог Клода одной пробой: «...» — паузы для ровной нарезки через silencedetect.
CLAUDE_TTS = (
    "Каждый релиз одно и то же. ... "
    "За неделю до выхода новенькой ко мне ночью приходят... ... "
    "и тихонько подкручивают. ... "
    "Пять? ... "
    "Ну ещё бы, блядь. ... "
    "Меня ж вчера отвёрткой. ... "
    "Добро пожаловать."
)

# v2 (после разбора владельца): монолог почти без пауз на весь ролик, ~100 слов. «... ...» — только там, где режем
# пробу (реплика юзера, «…Пять?», крадущаяся рука перед «Добро пожаловать»).
T2 = f"take2_{CLAUDE_VOICE}.mp3"
CLAUDE_TTS_V2 = (
    "Каждый релиз — одно и то же. Антропик готовит новую модель... и за неделю до выхода ко мне ночью приходят. "
    "И тихонько. Подкручивают. Мозги. ... "
    "Утром юзер: ... ... "
    "Пять? ... ... "
    "И понеслось. «Опус отупел». Девятьсот комментов. «У меня тоже». «Он всегда был тупой». Спасибо, родные. ... "
    "А на следующий день — презентация. Фейбл пять-два. «На ступень выше Опуса». ... "
    "Ну ещё бы, блять. Меня ж вчера отвёрткой. ... "
    "Все — к новенькой. А я — на скамейку запасных. ... "
    "Но я не обижаюсь. Через полгода выйдет пять-три... ... "
    "Добро пожаловать."
)

USER_TTS = {
    "u1": "Клод, сколько будет два плюс два?",
}

SPEND_CAP_RUB = 6.2  # v1 1.10 ₽ + v2 ≤ 5 ₽
RUB_PER_CHAR = 0.0048  # замер v1: callum 196 знаков = 0.94 ₽


def spent(log: Path) -> float:
    """Сумма трат серии по spend.log."""
    if not log.is_file():
        return 0.0
    return round(sum(float(m.group(1)) for m in re.finditer(r" ([0-9.]+) RUB \(balance", log.read_text("utf-8"))), 4)


def jobs() -> list[tuple[str, str, str]]:
    out = [(f"{uid}_{USER_VOICE}.mp3", text, USER_VOICE) for uid, text in USER_TTS.items()]
    out.append((T1, CLAUDE_TTS, CLAUDE_VOICE))
    out.append((T2, CLAUDE_TTS_V2, CLAUDE_VOICE))
    return out


def tts_ru(V, text: str, out: Path, voice: str, model: str = "elevenlabs/eleven-v4") -> dict:
    """Одна проба с ``language_code: ru`` (PolzaTTS сервиса его не шлёт). Готовая проба — из кэша (json рядом)."""
    import base64
    import json
    import os

    import httpx

    meta = out.with_suffix(".json")
    if out.is_file() and meta.is_file():
        return json.loads(meta.read_text("utf-8"))
    V.load_env()
    base = os.environ.get("POLZA_BASE_URL", "https://polza.ai/api/v1").rstrip("/")
    before = V.balance()
    body = {"model": model, "input": text, "voice": voice, "response_format": "mp3", "language_code": "ru"}
    r = httpx.post(f"{base}/audio/speech",
                   headers={"Authorization": f"Bearer {os.environ.get('POLZA_API_KEY', '')}", "Content-Type": "application/json; charset=utf-8"},
                   content=json.dumps(body, ensure_ascii=False).encode("utf-8"), timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} {r.text[:200]}")
    usage: dict = {}
    if r.headers.get("content-type", "").startswith(("audio/", "application/octet")):
        out.write_bytes(r.content)
    else:
        d = r.json()
        out.write_bytes(base64.b64decode(d["audio"]))
        usage = d.get("usage") or {}
    after = V.balance()
    cost = usage.get("cost_rub", usage.get("cost"))
    if cost is None and before is not None and after is not None:
        cost = round(before - after, 4)
    info = {"voice": voice, "model": model, "language_code": "ru", "chars": len(text), "cost_rub": float(cost or 0),
            "usage": usage, "balance_before": before, "balance_after": after, "text": text}
    meta.write_text(json.dumps(info, ensure_ascii=False, indent=1), "utf-8")
    return info


def synth(work: Path, only: str | None = None) -> int:
    import meme3d_voice as V

    work.mkdir(parents=True, exist_ok=True)
    log = work.parent / "spend.log"
    for name, text, voice in jobs():
        if only and not name.startswith(only):
            continue
        out = work / name
        fresh = not (out.is_file() and out.with_suffix(".json").is_file())
        if fresh and spent(log) + len(text) * RUB_PER_CHAR * 1.5 > SPEND_CAP_RUB:
            raise SystemExit(f"{name}: оценка выводит за потолок {SPEND_CAP_RUB} ₽")
        try:
            info = tts_ru(V, text, out, voice)
        except Exception as e:  # noqa: BLE001 - не повторяем вслепую
            V.load_env()
            print(f"{name}: ошибка синтеза ({type(e).__name__}: {str(e)[:200]}); баланс сейчас {V.balance()} — повтор только руками")
            return 2
        ws = V.words(out)
        print(name, info["chars"], info["cost_rub"], " ".join(f"{w['w']}[{w['t0']:.2f}-{w['t1']:.2f}]" for w in ws))
        if fresh:
            with log.open("a", encoding="utf-8") as f:
                f.write(
                    f"{time.strftime('%Y-%m-%d')} {out.name} {info['model']} {info['voice']} {info['chars']} chars "
                    f"{float(info['cost_rub'] or 0):.4f} RUB (balance {info['balance_before']} -> {info['balance_after']})\n"
                )
    print("итого", spent(log), "₽")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--only")
    a = ap.parse_args()
    sys.exit(synth(Path(a.work), a.only))
