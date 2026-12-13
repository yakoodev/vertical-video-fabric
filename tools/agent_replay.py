#!/usr/bin/env python3
"""Проиграть журнал вызовов агента (JSONL, app/agent_repro.py) на клипе через MCP сервиса — repro бага агента.

    export VVF_URL=http://localhost:8088          # по умолчанию
    export VVF_TOKEN=...                          # или VVF_TOKEN_FILE=/path/to/api_token.txt

    agent_replay.py fetch 812 -o calls.jsonl      # журнал клипа 812 (GET /api/clip-plans/812/agent-calls)
    agent_replay.py play calls.jsonl --clip 900   # проиграть правки на клипе 900 (обычно копия 812)
    agent_replay.py play calls.jsonl --clip 900 --all --until 14   # все вызовы, по строку 14 включительно
    agent_replay.py play calls.jsonl --clip 900 --dry              # только показать, что будет вызвано

Каждый вызов идёт ``tools/call`` по имени с теми же аргументами (``clip_id`` — целевой клип). Ответ — построчно:
номер, инструмент, ok тогда → ok сейчас; расхождения в конце. Только стандартная библиотека.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("VVF_URL", "http://localhost:8088").rstrip("/")


def _token() -> str:
    token = os.environ.get("VVF_TOKEN", "").strip()
    path = os.environ.get("VVF_TOKEN_FILE", "").strip()
    if not token and path:
        with open(path, encoding="utf-8") as f:
            token = f.read().strip()
    return token


def _request(method: str, path: str, body: object | None = None, timeout: int = 600) -> bytes:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method)
    token = _token()
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json, text/event-stream")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def load(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("tool"):
                rows.append(item)
    return rows


def plan(rows: list[dict], everything: bool = False, until: int | None = None) -> list[tuple[int, dict]]:
    """Что проигрывать: (номер строки, запись). Без ``everything`` — только правки (``mutating``); строки без
    аргументов (``truncated``) пропускаются."""
    out = []
    for index, row in enumerate(rows):
        if until is not None and index > until:
            break
        if row.get("truncated") or (not everything and not row.get("mutating")):
            continue
        out.append((index, row))
    return out


def tools_call(name: str, arguments: dict, request_id: int) -> dict:
    body = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    reply = json.loads(_request("POST", "/mcp", body).decode("utf-8"))
    if "error" in reply:
        return {"isError": True, "content": [{"type": "text", "text": str(reply["error"].get("message"))}]}
    return reply.get("result") or {}


def play(rows: list[dict], clip_id: int, *, everything: bool = False, until: int | None = None, dry: bool = False) -> int:
    mismatches = []
    for index, row in plan(rows, everything, until):
        args = {**(row.get("args") or {}), "clip_id": clip_id}
        if dry:
            print(f"{index:4d} {row['tool']} {json.dumps(row.get('args') or {}, ensure_ascii=False)[:160]}")
            continue
        result = tools_call(row["tool"], args, index + 1)
        now_ok = not result.get("isError")
        was_ok = bool(row.get("ok"))
        mark = "=" if now_ok == was_ok else "≠"
        text = ((result.get("content") or [{}])[0].get("text") or "")[:160] if not now_ok else ""
        print(f"{index:4d} {mark} {row['tool']}: тогда {'ok' if was_ok else 'ошибка'} → сейчас "
              f"{'ok' if now_ok else 'ошибка'} {text}")
        if now_ok != was_ok:
            mismatches.append(index)
    if mismatches:
        print(f"расхождения в строках: {', '.join(map(str, mismatches))}")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Журнал вызовов агента: скачать и проиграть")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="скачать журнал клипа")
    f.add_argument("clip", type=int)
    f.add_argument("-o", "--out", default="")
    p = sub.add_parser("play", help="проиграть журнал на клипе")
    p.add_argument("file")
    p.add_argument("--clip", type=int, required=True, help="на каком клипе проигрывать (лучше копия)")
    p.add_argument("--all", action="store_true", help="все вызовы, а не только правки")
    p.add_argument("--until", type=int, default=None, help="по эту строку журнала включительно")
    p.add_argument("--dry", action="store_true", help="только показать")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "fetch":
            data = _request("GET", f"/api/clip-plans/{args.clip}/agent-calls").decode("utf-8")
            if args.out:
                with open(args.out, "w", encoding="utf-8") as fh:
                    fh.write(data)
                print(f"{args.out}: {len(data.splitlines())} вызовов")
            else:
                sys.stdout.write(data)
            return 0
        return play(load(args.file), args.clip, everything=args.all, until=args.until, dry=args.dry)
    except urllib.error.URLError as exc:
        print(f"сервис не ответил ({BASE}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
