"""Требования площадок к готовому файлу (``app/clip_qc.py``): TikTok, YouTube Shorts, Instagram Reels.

Таблица — ПРИБЛИЖЕНИЕ на 11.2026 по справкам площадок и спецификациям загрузки (меняются от версии к версии):

* TikTok — вертикаль 1080×1920 (9:16), 23–60 к/с, MP4/MOV, H.264/H.265 + AAC; из приложения до 10 мин
  (с компьютера — до 60 мин), вес с телефона ≈ 287 МБ (веб примет больше);
* YouTube Shorts — вертикаль или квадрат, до 3 мин (с 15.10.2024), рекомендации загрузки YouTube: MP4, H.264,
  AAC, 24–60 к/с; вес по факту не ограничен (256 ГБ) — горизонталь Shorts не станет;
* Instagram Reels — 9:16, 1080×1920, 23–60 к/с, MP4/MOV, H.264/HEVC + AAC 48 кГц, от 3 с до 3 мин (в ленту Reels),
  вес ≤ 300 МБ (спецификация Graph API для Reels).

Статус строки: ✗ — площадка не примет или ролик не станет коротким (длина, кодек, контейнер, вес, горизонталь
у Shorts); ! — примет, но хуже (не 1080×1920, fps вне 23–60, не AAC, не yuv420p, не 9:16).
"""

from __future__ import annotations

from typing import Any

from app.render_qc import SHORTS_MAX_SEC

REQUIREMENTS: dict[str, dict] = {
    "tiktok": {"name": "TikTok", "size": (1080, 1920), "fps": (23.0, 60.0), "min_sec": 3.0, "max_sec": 600.0,
               "max_mb": 287.0, "containers": ("mp4", "mov"), "vcodecs": ("h264", "hevc"), "acodecs": ("aac",),
               "square_ok": False},
    "shorts": {"name": "YouTube Shorts", "size": (1080, 1920), "fps": (24.0, 60.0), "min_sec": 1.0,
               "max_sec": SHORTS_MAX_SEC, "max_mb": 256 * 1024.0, "containers": ("mp4", "mov", "webm"),
               "vcodecs": ("h264", "hevc", "vp9", "av1"), "acodecs": ("aac", "opus", "mp3"), "square_ok": True},
    "reels": {"name": "Instagram Reels", "size": (1080, 1920), "fps": (23.0, 60.0), "min_sec": 3.0, "max_sec": 180.0,
              "max_mb": 300.0, "containers": ("mp4", "mov"), "vcodecs": ("h264", "hevc"), "acodecs": ("aac",),
              "square_ok": False},
}
ALIASES = {"tiktok": "tiktok", "tt": "tiktok", "shorts": "shorts", "youtube": "shorts", "yt": "shorts",
           "reels": "reels", "instagram": "reels", "ig": "reels"}
_CODEC_NAMES = {"h264": "H.264", "hevc": "H.265", "vp9": "VP9", "av1": "AV1", "aac": "AAC", "mp3": "MP3",
                "opus": "Opus", "prores": "ProRes"}


def pick_platforms(names: Any) -> list[str]:
    if isinstance(names, str):
        names = names.replace(";", ",").split(",")
    out: list[str] = []
    for raw in names if isinstance(names, (list, tuple, set)) else []:
        key = ALIASES.get(str(raw).strip().lower())
        if key and key not in out:
            out.append(key)
    return out or list(REQUIREMENTS)


def _row(what: str, value: str, need: str, status: str) -> dict:
    from app.clip_qc import MARK

    return {"what": what, "value": value, "need": need, "status": status, "mark": MARK[status]}


def _containers(name: str) -> set[str]:
    # ffprobe: «mov,mp4,m4a,3gp,3g2,mj2» у MP4 и MOV, «matroska,webm» у WebM/MKV
    parts = {p.strip() for p in name.split(",") if p.strip()}
    return {"mp4", "mov"} if "mp4" in parts or "mov" in parts else ({"webm"} if "webm" in parts else parts)


def platform_rows(info: dict, key: str) -> list[dict]:
    from app.clip_qc import FAIL, OK, WARN

    req = REQUIREMENTS[key]
    w, h, fps, dur = info["width"], info["height"], float(info["fps"] or 0), float(info["duration"] or 0)
    rows: list[dict] = []
    need_w, need_h = req["size"]
    if (w, h) == (need_w, need_h):
        rows.append(_row("кадр", f"{w}×{h}", f"{need_w}×{need_h}", OK))
    elif h and abs(w / h - 9 / 16) < 0.01:
        rows.append(_row("кадр", f"{w}×{h}", f"{need_w}×{need_h}", WARN))
    elif w > h:
        rows.append(_row("кадр", f"{w}×{h} (горизонталь)", f"{need_w}×{need_h} 9:16", FAIL if key == "shorts" else WARN))
    elif w == h and req["square_ok"]:
        rows.append(_row("кадр", f"{w}×{h} (квадрат)", f"{need_w}×{need_h} 9:16", WARN))
    else:
        rows.append(_row("кадр", f"{w}×{h}", f"{need_w}×{need_h} 9:16", WARN))
    lo, hi = req["fps"]
    rows.append(_row("fps", f"{fps:g} к/с", f"{lo:g}–{hi:g} к/с", OK if lo - 0.05 <= fps <= hi + 0.05 else WARN))
    if dur > req["max_sec"] + 0.05:
        rows.append(_row("длина", f"{dur:.1f} с", f"≤ {req['max_sec']:g} с", FAIL))
    elif dur < req["min_sec"]:
        rows.append(_row("длина", f"{dur:.1f} с", f"≥ {req['min_sec']:g} с", FAIL))
    else:
        rows.append(_row("длина", f"{dur:.1f} с", f"{req['min_sec']:g}–{req['max_sec']:g} с", OK))
    have = _containers(info.get("container") or "")
    rows.append(_row("контейнер", "/".join(sorted(have)).upper() or "?", "/".join(req["containers"]).upper(),
                     OK if have & set(req["containers"]) else FAIL))
    vc = info.get("vcodec") or ""
    rows.append(_row("видео", _CODEC_NAMES.get(vc, vc or "?"), "/".join(_CODEC_NAMES.get(c, c) for c in req["vcodecs"]),
                     OK if vc in req["vcodecs"] else FAIL))
    pix = info.get("pix_fmt") or ""
    rows.append(_row("цвет", pix or "?", "yuv420p", OK if pix in ("yuv420p", "yuvj420p") else WARN))
    ac = info.get("acodec") or ""
    if not info.get("has_audio"):
        rows.append(_row("звук", "нет", "/".join(_CODEC_NAMES.get(c, c) for c in req["acodecs"]), WARN))
    else:
        rows.append(_row("звук", _CODEC_NAMES.get(ac, ac or "?"), "/".join(_CODEC_NAMES.get(c, c) for c in req["acodecs"]),
                         OK if ac in req["acodecs"] else WARN))
    mb = float(info.get("size_bytes") or 0) / (1024 * 1024)
    need_mb = f"≤ {req['max_mb'] / 1024:g} ГБ" if req["max_mb"] >= 1024 else f"≤ {req['max_mb']:g} МБ"
    rows.append(_row("вес", f"{mb:.1f} МБ", need_mb, OK if mb <= req["max_mb"] else FAIL))
    return rows


def platform_table(info: dict, platforms: Any = None) -> list[dict]:
    from app.clip_qc import FAIL, OK, WARN

    out = []
    for key in pick_platforms(platforms):
        rows = platform_rows(info, key)
        status = FAIL if any(r["status"] == FAIL for r in rows) else WARN if any(r["status"] == WARN for r in rows) else OK
        out.append({"platform": key, "name": REQUIREMENTS[key]["name"], "status": status, "rows": rows})
    return out


def platform_findings(table: list[dict]) -> list[dict]:
    """Строка на площадку: ✓ с ключевыми числами или что не так."""
    from app.clip_qc import OK, finding

    out = []
    for item in table:
        bad = [r for r in item["rows"] if r["status"] != OK]
        if not bad:
            rows = {r["what"]: r["value"] for r in item["rows"]}
            text = (f"{item['name']}: {rows['кадр']}, {rows['fps']}, {rows['длина']}, {rows['видео']}/{rows['звук']}, "
                    f"{rows['контейнер']}, {rows['вес']}")
        else:
            text = f"{item['name']}: " + "; ".join(f"{r['mark']} {r['what']} {r['value']} (нужно {r['need']})" for r in bad)
        out.append(finding("platform", item["status"], text, platform=item["platform"]))
    return out
