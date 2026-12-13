"""Стандартный MIDI-файл (.mid, SMF 0/1) ↔ ноты «Музыки» (docs/audio-plugins.md, этап 2). Без зависимостей.

Ноты — в долях (четверть = 1): ``{pitch, start, dur, vel}``. Чтение: каждая пара (дорожка файла, канал) — своя
дорожка; канал 10 (номер 9 с нуля) — барабаны General MIDI; темп — первый из файла. Запись: одна дорожка (SMF 0),
480 тиков на долю, темп и имя.
"""

from __future__ import annotations

import struct
from typing import Any

PPQ_OUT = 480
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_NOTES = 20000


class MidiError(ValueError):
    """Файл не читается как MIDI."""


def _varlen(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if pos >= len(data):
            raise MidiError("MIDI: файл оборван")
        byte = data[pos]
        pos += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, pos
    raise MidiError("MIDI: испорченная длина события")


def _write_varlen(value: int) -> bytes:
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))


def read_midi(data: bytes) -> dict:
    """``.mid`` → ``{tempo, ppq, tracks: [{name, channel, drums, notes}]}`` (пустые дорожки отброшены)."""
    if len(data) > MAX_FILE_BYTES:
        raise MidiError("MIDI: файл больше 2 МБ")
    if data[:4] != b"MThd" or len(data) < 14:
        raise MidiError("это не MIDI-файл (нет заголовка MThd)")
    hlen, fmt, ntracks, division = struct.unpack(">IHHH", data[4:14])
    if division & 0x8000:
        raise MidiError("MIDI: время в SMPTE-кадрах не поддерживается — сохраните файл с долями (PPQ)")
    ppq = division or 480
    pos = 8 + hlen
    tempo: float | None = None
    groups: dict[tuple[int, int], dict] = {}
    total = 0
    for t_index in range(ntracks):
        if data[pos:pos + 4] != b"MTrk":
            break
        (length,) = struct.unpack(">I", data[pos + 4:pos + 8])
        chunk, pos = data[pos + 8:pos + 8 + length], pos + 8 + length
        name = ""
        tick = 0
        i = 0
        status = 0
        open_notes: dict[tuple[int, int], list[tuple[int, int]]] = {}
        while i < len(chunk):
            delta, i = _varlen(chunk, i)
            tick += delta
            if i >= len(chunk):
                break
            byte = chunk[i]
            if byte == 0xFF:  # мета-событие
                kind = chunk[i + 1] if i + 1 < len(chunk) else 0
                size, i = _varlen(chunk, i + 2)
                body = chunk[i:i + size]
                i += size
                if kind == 0x51 and size == 3 and tempo is None:
                    tempo = round(60_000_000 / max(1, int.from_bytes(body, "big")), 3)
                elif kind == 0x03 and not name:
                    name = body.decode("utf-8", errors="replace").strip()[:60]
                elif kind == 0x2F:
                    break
                continue
            if byte in (0xF0, 0xF7):  # sysex
                size, i = _varlen(chunk, i + 1)
                i += size
                continue
            if byte & 0x80:
                status = byte
                i += 1
            elif not status:
                raise MidiError("MIDI: событие без статуса")
            kind, channel = status & 0xF0, status & 0x0F
            need = 1 if kind in (0xC0, 0xD0) else 2
            args = chunk[i:i + need]
            i += need
            if kind not in (0x80, 0x90) or len(args) < 2:
                continue
            pitch, vel = args[0], args[1]
            key = (channel, pitch)
            if kind == 0x90 and vel > 0:
                open_notes.setdefault(key, []).append((tick, vel))
                continue
            starts = open_notes.get(key)
            if not starts:
                continue
            start, start_vel = starts.pop(0)
            group = groups.setdefault((t_index, channel), {"name": name, "channel": channel + 1,
                                                           "drums": channel == 9, "notes": []})
            if total < MAX_NOTES:
                group["notes"].append({"pitch": pitch, "start": round(start / ppq, 4),
                                       "dur": round(max(1, tick - start) / ppq, 4), "vel": start_vel})
                total += 1
        for (channel, pitch), starts in open_notes.items():  # без note off — до конца дорожки
            for start, start_vel in starts:
                group = groups.setdefault((t_index, channel), {"name": name, "channel": channel + 1,
                                                               "drums": channel == 9, "notes": []})
                group["notes"].append({"pitch": pitch, "start": round(start / ppq, 4),
                                       "dur": round(max(1, tick - start) / ppq, 4), "vel": start_vel})
        for (ti, _), group in groups.items():
            if ti == t_index and not group["name"]:
                group["name"] = name
    tracks = []
    for (_, channel), group in sorted(groups.items()):
        if not group["notes"]:
            continue
        group["notes"].sort(key=lambda n: (n["start"], n["pitch"]))
        group["name"] = group["name"] or ("Барабаны" if group["drums"] else f"Канал {channel + 1}")
        tracks.append(group)
    if not tracks:
        raise MidiError("в MIDI-файле нет нот")
    return {"tempo": tempo, "ppq": ppq, "tracks": tracks, "truncated": total >= MAX_NOTES}


def write_midi(notes: list[dict[str, Any]], tempo: float = 120, *, name: str = "", channel: int = 0) -> bytes:
    """Ноты → SMF 0: темп, имя дорожки, ноты на канале ``channel`` (9 — барабаны)."""
    events: list[tuple[int, int, bytes]] = []
    for n in notes:
        pitch = int(min(127, max(0, round(float(n["pitch"])))))
        vel = int(min(127, max(1, round(float(n.get("vel", 100))))))
        on = max(0, round(float(n["start"]) * PPQ_OUT))
        off = max(on + 1, round((float(n["start"]) + float(n.get("dur", 1))) * PPQ_OUT))
        events.append((on, 1, bytes([0x90 | channel, pitch, vel])))
        events.append((off, 0, bytes([0x80 | channel, pitch, 0])))
    events.sort(key=lambda e: (e[0], e[1]))
    usec = int(round(60_000_000 / max(1.0, float(tempo))))
    body = bytearray()
    label = name.encode("utf-8")[:120]
    if label:
        body += b"\x00\xff\x03" + _write_varlen(len(label)) + label
    body += b"\x00\xff\x51\x03" + usec.to_bytes(3, "big")
    body += b"\x00\xff\x58\x04\x04\x02\x18\x08"  # размер 4/4
    tick = 0
    for at, _, msg in events:
        body += _write_varlen(at - tick) + msg
        tick = at
    body += b"\x00\xff\x2f\x00"
    return (b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ_OUT) + b"MTrk" + struct.pack(">I", len(body)) + bytes(body))
