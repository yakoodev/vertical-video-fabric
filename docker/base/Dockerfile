# Базовый образ сервиса: всё тяжёлое и редко меняющееся — системные пакеты, Python-зависимости (torch/demucs,
# faster-whisper), node_modules рантайма, паки медиа, модели автофокуса, шрифты, TikTok-подпись, bgutil.
# Основной Dockerfile начинается с FROM ${BASE_IMAGE} и кладёт сверху только код (app/, node/, tools/, фронтенд).
# Правка кода базу не трогает: в её контекст уходят только файлы из Dockerfile.dockerignore рядом.
#
# Сборка (из корня репозитория, подробно — docs/deploy.md, раздел «Базовый образ»):
#   python docker/base/tag.py                     # тег по хэшу входов: vertical-video-fabric-base:<дата>-<хэш>
#   docker build -f docker/base/Dockerfile --build-arg BASE_INPUTS=<хэш> -t <тег> -t vertical-video-fabric-base:latest .
#
# Память: стадия одна, тяжёлые RUN идут строго по очереди (BuildKit параллелит только стадии); pip без кэша,
# torch — свой слой; MAKEFLAGS/CMAKE_BUILD_PARALLEL_LEVEL=2 на случай сборки колёс из исходников.
FROM node:24-bookworm-slim

ARG TIKTOK_UPLOADER_REF=73475dbb67be5d8e5e7181af665fbf7f0db7fff4
# Только на время сборки (ARG виден RUN как переменная окружения, в образ не попадает).
ARG MAKEFLAGS=-j2
ARG CMAKE_BUILD_PARALLEL_LEVEL=2

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10 \
    DATA_DIR=/data \
    NODE_ENV=production \
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 \
    PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium \
    PATH="/opt/venv/bin:${PATH}" \
    TIKTOK_VENDOR_ROOT=/opt/TiktokAutoUploader \
    BGUTIL_POT_HOME=/opt/bgutil-pot/server

WORKDIR /app

# chromium — и TikTok-подпись, и SVG → webm (app/svg_webm.py, node/svg-to-webm.mjs, headless покадрово).
# fonts-dejavu-core — запасной шрифт Chromium (~1.5 МБ): шрифты сервиса конвертер подключает сам, а глифы
# своих SVG вне них без системного шрифта рисовались бы квадратами.
# aria2 — источники из торрентов (app/torrents.py, app/aria2.py): отдельная программа aria2c (GPL-2.0+, ~2 МБ),
# сервис говорит с ней по JSON-RPC на 127.0.0.1 и в свой код не линкует.
# xvfb — виртуальный экран для «Войти в браузере сервиса» (app/browser_login.py): Chromium с настоящим окном, владелец
# видит его кадрами CDP screencast на странице сервиса (без VNC). Поднимается только на время входа, ~5–15 МБ к образу
# (библиотеки X/mesa уже тянет chromium). Нет xvfb — вход идёт без окна, хуже для площадок.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        aria2 \
        ca-certificates \
        chromium \
        fonts-dejavu-core \
        ffmpeg \
        git \
        libglib2.0-0 \
        python3 \
        python3-pip \
        python3-venv \
        xvfb \
    && rm -rf /var/lib/apt/lists/*

# Владелец /app и /data — node (как раньше давал chown -R в конце образа). Файлы под /app ниже пишутся сразу от node
# (COPY --chown, USER node) — без chown -R по готовым пакам, который продублировал бы их в новом слое.
RUN mkdir -p /app/vendor/packs /data && chown -R node:node /app /data

# Content packs for motion layers (Twemoji, stickers, SFX, meme templates) and CC0 3D models for
# node/scene3d (Kenney furniture, Quaternius characters + animations, ~55 MB):
# fetched at build time with pinned versions + sha256 (stdlib-only script, data
# only — nothing downloaded is executed). PACKS_SKIP=imgflip skips
# the meme templates if i.imgflip.com is unreachable from the build network;
# PACKS_SKIP=kenney-furniture,quaternius-characters,quaternius-animations skips the 3D models.
# Набор паков входит в тег базы (docker/base/tag.py --packs-skip): другой PACKS_SKIP — другая база.
ARG PACKS_SKIP=""
USER node
COPY --chown=node:node tools/fetch_packs.py /app/tools/fetch_packs.py
RUN python3 /app/tools/fetch_packs.py /app/vendor/packs --skip "${PACKS_SKIP}"
# Background music (CC0, pinned sha256) — own layer: editing the track list
# does not re-download every pack above.
COPY --chown=node:node tools/fetch_music.py /app/tools/fetch_music.py
RUN python3 /app/tools/fetch_music.py /app/vendor/packs
# Montage SFX (CC0, pinned sha256): rebuilds the "freesound" pack from the curated
# list in fetch_sfx.py on top of the one above and swaps its packs.json entry —
# editing the sound list does not re-download every pack.
COPY --chown=node:node tools/fetch_sfx.py /app/tools/fetch_sfx.py
RUN python3 /app/tools/fetch_sfx.py /app/vendor/packs
USER root

RUN python3 -m venv /opt/venv

# Отделение вокала (demucs htdemucs) для текста песни по слогам: app/lyrics_audio.py, «клип на песню». Отдельный venv,
# чтобы torch не спорил с зависимостями сервиса; CPU-сборка torch. Веса (~80 МБ) качаются при первом запуске в том
# данных (/data/torch-models), дальше без сети. torch — отдельным слоем: самый тяжёлый pip-шаг, падение сборки после
# него не перекачивает колесо.
RUN python3 -m venv /opt/demucs \
    && /opt/demucs/bin/pip install --no-cache-dir --progress-bar off --upgrade pip
RUN /opt/demucs/bin/pip install --no-cache-dir --progress-bar off torch torchaudio \
        --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple
RUN /opt/demucs/bin/pip install --no-cache-dir --progress-bar off "demucs==4.1.0" soundfile
ENV DEMUCS_CMD="/opt/demucs/bin/python|-m|demucs" \
    TORCH_HOME=/data/torch-models

COPY --chown=node:node requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --progress-bar off -r /app/requirements.txt
# Подбор видеомемов по смыслу (app/text_embed.py): ONNX multilingual-e5-small int8 (~135 МБ) не вшит в образ —
# качается с Hugging Face при первом мем-эдите/поиске в том данных (/data/embed-models, как whisper-models),
# дальше без сети. Нет сети — подбор по словам. EMBED_MODEL=off выключает, EMBED_MODEL_DIR — свой каталог.

# DNN models for the deterministic autofocus, vendored so the build needs no
# network (both degrade gracefully at runtime if absent):
#  - YuNet: face detection (Haar fallback).
#  - YOLOX (OpenCV Zoo, Apache-2.0): person/object detection — the main subject signal.
ENV YUNET_MODEL=/opt/models/yunet.onnx \
    YOLOX_MODEL=/opt/models/yolox_nano.onnx
COPY vendor/yunet.onnx /opt/models/yunet.onnx
COPY vendor/yolox_nano.onnx /opt/models/yolox_nano.onnx

RUN git clone https://github.com/makiisthenes/TiktokAutoUploader.git /opt/TiktokAutoUploader \
    && cd /opt/TiktokAutoUploader \
    && git checkout ${TIKTOK_UPLOADER_REF} \
    && python3 -c "from pathlib import Path; p=Path('/opt/TiktokAutoUploader/tiktok_uploader/tiktok-signature/index.js'); s=p.read_text(); s=s.replace('\"--start-maximized\",', '\"--start-maximized\",\\n    \"--no-sandbox\",\\n    \"--disable-setuid-sandbox\",'); s=s.replace('headless: true,\\n      args:', 'headless: true,\\n      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,\\n      args:'); p.write_text(s)" \
    && cd /opt/TiktokAutoUploader/tiktok_uploader/tiktok-signature \
    && npm install \
    && npm cache clean --force

# PO-токены YouTube (bgutil, режим «скрипт»): yt-dlp сам запускает `node build/generate_once.js`
# на каждый токен (app/ytdlp_net.py, BGUTIL_POT_HOME). Версия совпадает с pip-плагином
# bgutil-ytdlp-pot-provider в requirements.txt (потому и живёт в базе, а не в стадии фронтенда); tsc — только при
# сборке, в образ — build/ и рабочие node_modules. Архив релиза закреплён sha256.
ARG BGUTIL_POT_VERSION=2.0.2
ARG BGUTIL_POT_SHA256=1f2ae9ec39405b8e80397dfc2551f58deed09d8dff4b2b8fbc314df8e091c0a1
ADD --checksum=sha256:${BGUTIL_POT_SHA256} \
    https://github.com/Brainicism/bgutil-ytdlp-pot-provider/archive/refs/tags/${BGUTIL_POT_VERSION}.tar.gz /tmp/bgutil.tar.gz
RUN mkdir -p /tmp/bgutil /opt/bgutil-pot \
    && tar xzf /tmp/bgutil.tar.gz -C /tmp/bgutil --strip-components=1 \
    && cd /tmp/bgutil/server && npm ci --include=dev --no-audit --no-fund && npx tsc \
    && npm prune --omit=dev --no-audit --no-fund \
    && mv /tmp/bgutil/server /opt/bgutil-pot/server \
    && rm -rf /tmp/bgutil /tmp/bgutil.tar.gz \
    && npm cache clean --force

# Рантайм-зависимости node/ (@napi-rs/canvas, meshoptimizer, undici, youtubei.js; dev — нет).
USER node
COPY --chown=node:node package.json package-lock.json* /app/
RUN npm install --omit=dev --no-audit --no-fund && npm cache clean --force
# Fonts for motion layers (OFL, committed to the repo — see vendor/fonts/LICENSES.md). Последним слоем базы:
# новый шрифт пересобирает только его.
COPY --chown=node:node vendor/fonts /app/vendor/fonts
# Каталог шрифтов (app/font_catalog.json, OFL-1.1, полная кириллица): семейства, которых нет в vendor/fonts,
# качаются статичными TTF Google Fonts по закреплённым URL + sha256 в ту же папку + реестр catalog-fonts.json.
# Не скачалось — алиас на запасной шрифт (сборка не падает); FONTS_CATALOG=offline — без сети.
ARG FONTS_CATALOG=""
COPY --chown=node:node app/font_catalog.json /app/app/font_catalog.json
COPY --chown=node:node tools/fetch_fonts.py /app/tools/fetch_fonts.py
RUN python3 /app/tools/fetch_fonts.py /app/vendor/fonts $( [ "${FONTS_CATALOG}" = "offline" ] && echo --offline )
USER root

# Хэш входов базы (docker/base/tag.py): по нему `tag.py --check` видит, что база устарела.
ARG BASE_INPUTS=unknown
LABEL org.opencontainers.image.title="vertical-video-fabric-base" \
      vvf.base.inputs="${BASE_INPUTS}"
