"""Паспорт звуков паков (app/sfx_meta.json) — замер по настоящим файлам.

    python tools/sfx_meta.py [PACKS_DIR] [--out app/sfx_meta.json]

PACKS_DIR — каталог паков как в образе (``/app/vendor/packs``: ``packs.json`` + папки паков); по умолчанию
``vendor/packs``. Паки собирает сборка образа (tools/fetch_packs.py, tools/fetch_sfx.py), в репозитории их нет:
на машине разработчика их можно скопировать из контейнера (``docker cp <app>:/app/vendor/packs/freesound …``).

Для каждого звука паков вида ``sfx`` (freesound, tension, kenney-*):

* способ точки синхронизации (``sync.how``) по роли: петли и фоны — ``loop``; вжух и райзер — ``peak`` (событие
  совпадает с пиком пролёта / вершиной); реакции зала и тромбон — ``onset`` (нарастают сами, но начинаются на
  событии); всё остальное — ``auto``: атака (пик спектрального потока в первых 0.5 с),
  а если звук нарастает (удар в конце подъёма, брам) — его пик;
* замер app/sfx_meta.analyze: форма, уровни, ``sync.at``, ``level_under_voice``;
* ``use_for`` — виды событий app/sfx_rules.py по имени и тегам плюс русские теги пака; ``avoid_for`` — по роли.

Файл пишется детерминированно (сортировка, округления): повторный запуск на тех же паках даёт тот же файл.
Синтетику сюда не добавлять: правило владельца — только настоящие записи (SFX Kit kasfulk не берём, только схему).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import sfx_meta  # noqa: E402

# Виды событий app/sfx_rules.py (и смежные) по словам в имени файла и тегах.
KIND_WORDS: dict[str, tuple[str, ...]] = {
    "transition": ("whoosh", "вжух", "swoosh", "whip", "хлыст", "переход", "hit-transition"),
    "shout": ("boom", "бум", "impact-", "braam", "брам", "-drop", "дроп", "punch", "кулак"),
    "ding": ("pop", "поп", "ding", "появление"),
    "awkward": ("scratch", "скретч", "crickets"),
    "build": ("riser", "райзер", "нагнетание"),
    "reaction": ("laugh", "смех", "applause", "аплодисменты", "cheer", "gasp", "aww", "зал"),
}
SWELL_WORDS = ("whoosh", "вжух", "swoosh")
RISE_WORDS = ("riser", "райзер")
# Реакция (смех, ах, аплодисменты, тромбон провала) нарастает сама, но начинаться должна на событии: по атаке.
REACTION_WORDS = ("laugh", "смех", "applause", "аплодисменты", "cheer", "gasp", "aww", "зал", "тромбон", "фейл")
AVOID: dict[str, list[str]] = {
    "transition": ["склейка внутри одной сцены (вырезанная пауза)"],
    "shout": ["тихий или нежный момент", "один и тот же удар чаще раза в 4 с"],
    "ding": ["драма и серьёзный момент"],
    "awkward": ["момент, где реакция громкая (это не неловкость)"],
    "build": ["нагнетание без развязки после"],
    "reaction": ["поверх ключевой фразы", "серьёзный момент"],
    "loop": ["короткий акцент на событие"],
    "ui": ["монтажный акцент в ролике (интерфейсные клики владелец назвал дешёвыми)"],
}
UI_PACKS = ("kenney-interface", "kenney-ui")


def _words(item: dict) -> str:
    return " ".join([str(item.get("file") or ""), str(item.get("name") or ""),
                     *[str(t) for t in item.get("tags") or []]]).casefold()


def classify(pack_id: str, item: dict) -> dict:
    """{how, meets, kinds} по роли файла, имени и тегам."""
    text = _words(item)
    kinds = [k for k, words in KIND_WORDS.items() if any(w in text for w in words)]
    if pack_id.startswith("kenney-impact") and "footstep" in text:
        kinds = [k for k in kinds if k != "shout"] + ["footstep"]
    if item.get("loop") or str(item.get("role") or "") in ("music", "ambience"):
        return {"how": "loop", "meets": "loop", "kinds": ["bed"]}
    if any(w in text for w in RISE_WORDS):
        return {"how": "peak", "meets": "arrival", "kinds": kinds or ["build"]}
    if any(w in text for w in SWELL_WORDS) and "whip" not in text and "хлыст" not in text:
        return {"how": "peak", "meets": "move-peak", "kinds": kinds or ["transition"]}
    if any(w in text for w in REACTION_WORDS):
        return {"how": "onset", "meets": "action-start", "kinds": kinds}
    return {"how": "auto", "meets": "", "kinds": kinds}


def entry(pack_id: str, item: dict, path: Path) -> dict:
    cls = classify(pack_id, item)
    got = sfx_meta.analyze(sfx_meta.decode(path), sfx_meta.RATE, cls["how"])
    meets = cls["meets"] or ("arrival" if got["how"] == "peak" else "instant")
    tags = [str(t) for t in item.get("tags") or []]
    use_for = list(dict.fromkeys(cls["kinds"] + [t for t in tags if not t.isascii()][:4]))
    avoid = []
    for kind in cls["kinds"] + (["loop"] if cls["how"] == "loop" else []) + (["ui"] if pack_id in UI_PACKS else []):
        avoid += AVOID.get(kind, [])
    return {
        "duration": got["duration"],
        "sync": {"at": got["sync_at"], "meets": meets, "how": got["how"]},
        "timing": got["timing"],
        "level": got["level"],
        "level_under_voice": got["level_under_voice"],
        "voice_share": got["voice_share"],
        "use_for": use_for,
        "avoid_for": list(dict.fromkeys(avoid)),
        "tags": tags,
    }


def build(packs_dir: Path) -> dict:
    index = json.loads((packs_dir / "packs.json").read_text(encoding="utf-8"))
    out: dict = {}
    for pack in sorted(index.get("packs") or [], key=lambda p: str(p.get("id"))):
        if pack.get("kind") != "sfx":
            continue
        pack_id = str(pack["id"])
        folder = packs_dir / pack_id
        items = {}
        for item in sorted(pack.get("items") or [], key=lambda i: str(i.get("file"))):
            path = folder / str(item.get("file") or "")
            if not path.is_file():
                print(f"нет файла {pack_id}/{item.get('file')} — пропускаю", file=sys.stderr)
                continue
            items[item["file"]] = entry(pack_id, item, path)
        if items:
            out[pack_id] = items
    return {
        "version": sfx_meta.SCHEMA_VERSION,
        "generated_by": "tools/sfx_meta.py",
        "method": ("sync.at: onset — пик спектрального потока (кадр 512, шаг 128 при 22 050 Гц) в первых 0.5 с, "
                   "уточнённый по огибающей 2 мс; peak — максимум огибающей (RMS 10 мс, сглаживание 50 мс); loop — 0. "
                   "timing: −40/−20 дБ от пика огибающей. level_under_voice: −(3 + 9·доля 300–3400 Гц + превышение "
                   "громких 150 мс над −14 dBFS), −18…0 дБ. Звук ставится на «событие − sync.at»."),
        "schema_idea": "kasfulk/effectcraft-motion-skills assets/sfx-kit (MIT) — только схема, звуки свои (CC0-записи)",
        "packs": out,
    }


def dump(data: dict) -> str:
    """Компактно и читаемо: одна строка на звук."""
    head = {k: v for k, v in data.items() if k != "packs"}
    lines = ["{"]
    for k, v in head.items():
        lines.append(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},")
    lines.append(' "packs": {')
    packs = list(data["packs"].items())
    for pi, (pack_id, items) in enumerate(packs):
        lines.append(f"  {json.dumps(pack_id)}: {{")
        rows = list(items.items())
        for ii, (file, rec) in enumerate(rows):
            comma = "," if ii < len(rows) - 1 else ""
            lines.append(f"   {json.dumps(file)}: {json.dumps(rec, ensure_ascii=False, sort_keys=True)}{comma}")
        lines.append("  }" + ("," if pi < len(packs) - 1 else ""))
    lines.append(" }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("packs_dir", nargs="?", default=str(ROOT / "vendor" / "packs"))
    ap.add_argument("--out", default=str(sfx_meta.META_PATH))
    args = ap.parse_args(argv)
    data = build(Path(args.packs_dir))
    Path(args.out).write_text(dump(data), encoding="utf-8")
    total = sum(len(v) for v in data["packs"].values())
    print(f"{args.out}: {total} звуков в {len(data['packs'])} паках")
    return 0


if __name__ == "__main__":
    sys.exit(main())
