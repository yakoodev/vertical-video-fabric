"""Мем «Лоу-поли Клодик» (ремейк объяснялки video_45314) — синтез голоса Клодика (платно, Polza ElevenLabs, кэш проб).

    python tools/meme3d_lowpoly_voice.py D:/vvf-offload/memes/lowpoly_claude/work

Голос Клода — callum, как в сериях 4–12. Весь монолог — две пробы (оценка одной длинной пробы выходит за потолок
meme3d_voice.CAP_RUB); «...» — паузы, по ним реплики режутся (разметка — meme3d_lowpoly.LINES). Готовая проба не
перегенерируется (meme3d_voice.tts кэширует по файлу); траты — строкой в spend.log рядом с роликом, потолок ролика 10 ₽.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

CLAUDE_VOICE = "callum"
T1 = f"take1_{CLAUDE_VOICE}.mp3"
T2 = f"take2_{CLAUDE_VOICE}.mp3"
# Английские слова и числа — как произносятся («лоу-поли», «Вотсап», «двести семьдесят»), в субтитрах — цифрами.
TAKE1 = ("Шесть правил — и лоу-поли с Клодом готово. ... Пишем: сделай объяснялку про Клодика. ... Фу. Я что, мыльница? ... "
         "Раз: триста треугольников, плоские грани. ... Ай. Об меня теперь можно порезаться. ... "
         "Два: текстуры — шестьдесят четыре пикселя. ... Глаза и так квадратные. Куда ещё?! ... "
         "Три: кадр двести семьдесят на четыреста восемьдесят. ... Меня будто десять раз переслали в Вотсапе.")
TAKE2 = ("Четыре: вершины — к сетке, плюс дизеринг. ... Я дрожу. Это не баг, это девяносто восьмой. ... "
         "Пять: что объясняешь — разрежь. ... Подожди... я пустой внутри?! ... А где мои веса? ... "
         "Шесть... Стоп. Я что, всё время стоял столбом? ... Новая поза — на каждую фразу. ... Вот. Так. И вот так! ... "
         "Теперь подставь своё. Только меня не заменяй.")
SPEND_CAP_RUB = 10.0  # потолок ролика (бриф: ≤ 10 ₽)


def spent(log: Path) -> float:
    """Сумма трат ролика по spend.log (поле «… N RUB (balance …»)."""
    if not log.is_file():
        return 0.0
    return round(sum(float(m.group(1)) for m in re.finditer(r" ([0-9.]+) RUB \(balance", log.read_text("utf-8"))), 4)


def synth(work: Path) -> int:
    import meme3d_voice as V

    work.mkdir(parents=True, exist_ok=True)
    log = work.parent / "spend.log"
    for name, text in ((T1, TAKE1), (T2, TAKE2)):
        out = work / name
        fresh = not out.is_file()
        if fresh and spent(log) + len(text) * 9525.888 / 1e6 * 2 > SPEND_CAP_RUB:
            raise SystemExit(f"{name}: оценка выводит за потолок {SPEND_CAP_RUB} ₽")
        info = V.tts(text, out, CLAUDE_VOICE)
        ws = V.words(out)
        print(name, info["chars"], info["cost_rub"], " ".join(f"{w['w']}[{w['t0']:.2f}-{w['t1']:.2f}]" for w in ws))
        if fresh:
            with log.open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d')} {out.name} {info['model']} {info['voice']} {info['chars']} chars "
                        f"{info['cost_rub']:.4f} RUB (balance {info['balance_before']} -> {info['balance_after']})\n")
    print("итого", spent(log), "₽")
    return 0


if __name__ == "__main__":
    sys.exit(synth(Path(sys.argv[1])))
