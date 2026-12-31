"""Test isolation: tests must never touch the real data directory.

``app.main`` builds its store at import time from ``settings.db_path``, which
comes from ``DATA_DIR``. Inside the container ``DATA_DIR=/data`` — the working
database. ``test_core_api_flow`` repointed ``settings`` AFTER another test had
already imported ``app.main``, so it wrote straight into ``/data/app.sqlite``:
19 phantom "Lofi loop" audio tracks pointing at ``/tmp/pytest-…`` (they broke
renders), a fake YouTube account, 20 fake sources and 57 publishing jobs.

So: point ``DATA_DIR`` at a throwaway directory before anything imports
``app.*`` (conftest is loaded before the test modules), and refuse to run if
the settings still point anywhere else.
"""

from __future__ import annotations

import os
import tempfile

import pytest

_TEST_DATA = tempfile.mkdtemp(prefix="vvf-tests-")
os.environ["DATA_DIR"] = _TEST_DATA
os.environ.setdefault("POSTING_PROVIDER_MODE", "mock")
# Автоимпорт чата Twitch ходит в сеть — в тестах только явно (monkeypatch.setenv).
os.environ.setdefault("TWITCH_CHAT_AUTO_IMPORT", "0")
os.environ.setdefault("RENDER_LOUDNORM", "0")
# Автосведение после сборки объяснялки/ИИ-видео гоняет ffmpeg по стемам — в тестах только явно.
os.environ.setdefault("AUTO_MIX", "0")
# Фоновый сбор статистики площадок ходит в сеть — в тестах выключен.
os.environ.setdefault("STATS_INTERVAL_HOURS", "0")
# Размер загрузки yt-dlp узнаёт по сети — в тестах только явно (settings.download_size_probe).
os.environ.setdefault("DOWNLOAD_SIZE_PROBE", "0")
# Фон автопилота (Telegram long-polling) — в тестах не запускаем.
os.environ.setdefault("AUTOPILOT_WORKER", "0")
# Наблюдатель VOD (yt-dlp по сети) — тоже.
os.environ.setdefault("VOD_WATCH_WORKER", "0")
# Работник ИИ-видео (генерация по одобренным карточкам) — тесты зовут run_pending сами.
os.environ.setdefault("AIVIDEO_WORKER", "0")
# Браузер аккаунтов (заходы на TikTok/YouTube перед загрузкой и по расписанию) — в тестах только явно.
os.environ.setdefault("SESSION_KEEPALIVE", "0")
# Версия Chromium сервиса (настоящий UA браузерных путей, app/account_session.py) — в тестах неизвестна, если не задана явно.
os.environ.setdefault("SERVICE_CHROMIUM_VERSION", "none")
# Аккаунты без своего прокси в бою не ходят никуда (app/account_session.py); старые тесты публикации заводят аккаунты
# без прокси — им адрес «сервера» (заглушка площадки). Строгое правило проверяют тесты с явным ACCOUNT_PROXY_FALLBACK="".
os.environ.setdefault("ACCOUNT_PROXY_FALLBACK", "direct")
# Заголовок и описание после рендера ходят в Gemini — в тестах только явно (settings.auto_publish_meta).
os.environ.setdefault("AUTO_PUBLISH_META", "0")
# Защита синтеза TTS слушает начало файла Whisper-ом — в тестах только явно (guard=True / monkeypatch).
os.environ.setdefault("TTS_GUARD", "0")
# TinyASR в образе сервиса есть (/opt/tinyasr), на компьютере — нет: тесты Whisper не должны от этого зависеть.
os.environ.setdefault("TINYASR", "0")
# Смысловой подбор мемов качает модель с Hugging Face — в тестах подмена app.text_embed.EMBED или явно.
os.environ.setdefault("EMBED_MODEL", "off")
# Словарь слов для фильтра шума тиммейтов (app/meme_edit_team.py) скачивается — в тестах только явно.
os.environ.setdefault("WORDLIST_DOWNLOAD", "0")
# Превью «Ленты» собирает ffmpeg фоном — в тестах зовут feed_preview.process_pending сами.
os.environ.setdefault("FEED_PREVIEW_WORKER", "0")
# Референсы проектов скачиваются и разбираются фоном — в тестах зовут references.process_pending сами.
os.environ.setdefault("REFERENCES_WORKER", "0")
# Согласование объяснялок по 4 шагам (app/explainer_gates.py) — в тестах только явно (options.gates / settings).
os.environ.setdefault("EXPLAINER_GATES", "0")
# Модуль VST (контейнер vst) в тестах не зовём: в образе сервиса VST_URL задан, а тестовые файлы — не в общем томе.
# Тесты клиента модуля задают адрес сами (monkeypatch.setenv).
os.environ["VST_URL"] = ""


@pytest.fixture(autouse=True, scope="session")
def _refuse_real_data_dir():
    from app.settings import settings

    real = os.path.realpath(_TEST_DATA)
    if not os.path.realpath(str(settings.db_path)).startswith(real):
        pytest.exit(f"tests would write to a real database: {settings.db_path}", returncode=3)
    yield
