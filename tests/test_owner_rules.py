"""Сквозные правила владельца и маршрут инструментов по плейбукам (разбор встроенных агентов 17.11,
docs/review-2026-11-17-agents.md): правила одни для MCP, чата проекта и плейбука handoff; плейбук сам подгружает свои
узкие группы инструментов; каждый инструмент плейбука достижим из чата; готовое — в ленту."""

from __future__ import annotations

from app import chat_tools as CT
from app import playbooks
from app import project_chat_playbook as PB
from app.owner_rules import OWNER_RULES

# Ключевые слова правил: и в выжимке (системные промпты), и в плейбуке handoff — держим их вместе.
RULE_MARKS = ("contact_sheet", "с музыкой", "безопасной зоне", "feed_add_version", "render_clip_id", "CC0",
              "POW", "английских слов", "ИИ-музыки", "с телефона", "по ходу движения", "проба", "за ночь",
              "Кадр 0", "P0", "8/10", "сдавать / ещё проход", "исправлено / частично / осталось",
              "видимый результат", "сквозной герой",
              # разбор OpenFilm 30.11: правки человека и замки, точная цель, отчёт замерами, платное, «не сдаётся»
              "закрепил", "locked", "точная цель", "самопохвалы", "Платное", "0.6–1.4 с", "zero_scale")


def test_owner_rules_are_in_mcp_chat_and_handoff():
    from app.agent_api import MCP_INSTRUCTIONS
    from app.project_chat import _system

    assert OWNER_RULES in MCP_INSTRUCTIONS
    assert OWNER_RULES in _system({"id": 1, "project_id": 3}, [])
    assert OWNER_RULES in _system({"id": 1}, [])  # общий чат — тоже
    handoff = playbooks.get_playbook("handoff")["text"].replace("\n", " ")
    rules = OWNER_RULES.replace("\n", " ")
    for mark in RULE_MARKS:
        assert mark in rules, f"выжимка: нет «{mark}»"
        assert mark.lower() in handoff.lower(), f"handoff: нет «{mark}»"


def test_every_playbook_ends_with_a_handoff():
    """Владелец 16.11: всё готовое — в «Ленту». Плейбук, который делает ролик, ведёт к ней (сам или через handoff)."""
    for book in playbooks.list_playbooks():
        if book["name"] in ("meme-insert", "handoff"):  # правка внутри клипа; сам handoff
            continue
        text = playbooks.get_playbook(book["name"])["text"]
        assert "handoff" in text or "feed_add_version" in text, book["name"]


def test_playbook_tools_reachable_and_routed_to_named_groups():
    """Каждый инструмент из «Инструменты MCP» плейбука есть в чате, лежит в базе или в именованной группе (не в
    «other», которую модель не догадывается грузить), и после подгрузки групп плейбука он в объявлениях."""
    names = [p["name"] for p in playbooks.list_playbooks()] + ["series"]
    base = set(CT.base_names())
    for name in names:
        tools = PB.playbook_tools(name)
        assert tools, name
        for tool in tools:
            assert tool in base or CT.group_of(tool) not in (None, "other"), f"{name}: {tool} в группе other"
        active = set(CT.active_names(PB.groups_for(name)))
        assert set(tools) <= active, f"{name}: {sorted(set(tools) - active)}"


def test_pinned_playbook_preloads_its_narrow_groups_only():
    """«ок, делай полную» в переписке мувика не называет инструментов: game и feed — сразу, а тяжёлые общие группы
    (montage, audio…) — подсказкой load_tools по шагу, чтобы не слать 150 тыс. знаков объявлений в каждом ходе."""
    from app.ai.agent_loop import TurnState
    from app.project_chat import ThreadPolicy

    policy = ThreadPolicy(None, {"id": 1, "project_id": 9, "playbook": "frag-movie"}, [], "ок, делай полную", None, "")
    prompt = policy.prompt(TurnState(contents=[], emit=lambda *a, **k: None))
    assert {"game", "feed"} <= set(policy.groups)
    assert not set(policy.groups) & PB.HEAVY_GROUPS
    assert "АКТИВНЫЙ ПЛЕЙБУК «frag-movie»" in prompt and "load_tools([" in prompt and '"montage"' in prompt
    assert {"game_events", "feed_add_version"} <= {d["name"] for d in policy.declarations(True)}

    ad = ThreadPolicy(None, {"id": 2, "project_id": 9}, [], "Сделай рекламу сайта vtubika.store с озвучкой", None, "")
    ad.prompt(TurnState(contents=[], emit=lambda *a, **k: None))
    assert {"web", "voice", "feed"} <= set(ad.groups)


def test_groups_cleanup_and_load_tools_lists_every_group():
    # Раньше в «other» лежали web_search/page_*, game_events, meme_edit, шаблоны моушна, банк голосов.
    assert set(CT.group_tools("other")) <= {"describe_tool", "list_modules", "export_timeline_package"}
    assert "web_search" in CT.group_tools("web") and "game_events" in CT.group_tools("game")
    assert "snap_subtitles_to_speech" in CT.group_tools("subtitles") and "detect_avatar" in CT.group_tools("cuts")
    # 3D-серии больше не в каждом ходе: своя группа, по словам и у проекта вида series3d.
    assert not any(n.startswith("series3d_") for n in CT.base_names())
    assert "series3d" in CT.preload_for("сделай новую 3д-серию про лифт")
    assert "game" in CT.preload_for("собери мувик из боёв") and "web" in CT.preload_for("реклама сайта")
    load = CT.all_tools()["load_tools"]
    for group in CT.all_groups():
        assert group in load.description, group
    assert load.parameters["properties"]["groups"]["items"]["enum"] == CT.all_groups()


def test_series3d_project_preloads_its_group(tmp_path, monkeypatch):
    from app import projects as P
    from app.project_chat import _project_groups
    from test_data_foundation import _store

    store = _store(tmp_path, monkeypatch)
    s3d = P.create_project(store, "3D-серия", kind="series3d")["id"]
    other = P.create_project(store, "Сова", kind="other")["id"]
    assert _project_groups(store, s3d) == ("series3d",)
    assert _project_groups(store, other) == () and _project_groups(store, None) == ()
    assert _project_groups(store, 99999) == ()


def test_work_and_ship_rules_reach_every_agent():
    """Разбор OpenFilm 30.11: правки человека и замки, точная цель, отчёт замерами, платное — у всех агентов:
    MCP и чат проекта (OWNER_RULES), монтажёр клипа (CRAFT), голосовой монтаж (свой мозг и очередь Claude по MCP)."""
    from app import voice_edit_agent, voice_edit_mcp
    from app.ai.editor_agent_prompts import CRAFT
    from app.owner_rules import SHIP_RULES, WORK_RULES

    assert WORK_RULES in OWNER_RULES and SHIP_RULES in OWNER_RULES
    assert WORK_RULES in CRAFT and SHIP_RULES in CRAFT
    assert "{" not in WORK_RULES + SHIP_RULES  # промпт голосового монтажа идёт через str.format
    system = voice_edit_agent.SYSTEM.format(groups="-")
    for text in (system, voice_edit_mcp.INSTRUCTIONS):
        assert "locked" in text and "pinned" in text and "selection" in text and "без похвалы себе" in text


def test_publishing_preset_update_reaches_untouched_rows_only(tmp_path):
    """v25 «Publishing metadata»: нетронутая строка прошлой версии обновляется по отпечатку, правка владельца — нет."""
    import json

    from app.db import Database
    from app.db_prompt_fingerprints import DEFAULT_PROMPT_HASHES_KEY, preset_key, prompt_hash
    from app.default_prompts import DEFAULT_PROMPT_SEED_KEY, DEFAULT_PUBLISHING_PROMPT

    assert "Не просто X — это Y" in DEFAULT_PUBLISHING_PROMPT
    old = "\n".join(line for line in DEFAULT_PUBLISHING_PROMPT.splitlines()
                    if "slogan" not in line and "Встречайте" not in line and "money amounts" not in line
                    and "shown in the clip itself" not in line)
    key = preset_key("publishing", "Publishing metadata")

    def downgrade(db: Database, text: str, seeded: str) -> None:
        db.execute("UPDATE prompt_presets SET prompt = ? WHERE label = 'Publishing metadata'", (text,))
        hashes = json.loads(db.query_one("SELECT value_json FROM app_settings WHERE key = ?",
                                         (DEFAULT_PROMPT_HASHES_KEY,))["value_json"])
        hashes[key] = prompt_hash(seeded)
        db.execute("UPDATE app_settings SET value_json = ? WHERE key = ?", (json.dumps(hashes), DEFAULT_PROMPT_HASHES_KEY))
        db.execute("UPDATE app_settings SET value_json = ? WHERE key = ?", ('"20261116-prompts-v24"', DEFAULT_PROMPT_SEED_KEY))

    def publishing(db: Database) -> str:
        return db.query_one("SELECT prompt FROM prompt_presets WHERE label = 'Publishing metadata'")["prompt"]

    untouched = Database(tmp_path / "a.sqlite")
    untouched.init()
    downgrade(untouched, old, old)
    untouched.init()
    assert publishing(untouched) == DEFAULT_PUBLISHING_PROMPT

    edited = Database(tmp_path / "b.sqlite")
    edited.init()
    downgrade(edited, old + "\nмой текст", old)
    edited.init()
    assert publishing(edited).endswith("мой текст")
