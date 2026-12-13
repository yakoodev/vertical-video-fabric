# --- Stage 1: build the React SPA (only dist/ is copied into the final image) ---
FROM node:24-bookworm-slim AS frontend-build
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend ./
RUN npm run build
# Motion compositor: the same engine as the editor preview (frontend/src/motion),
# bundled into one .mjs for Node; @napi-rs/canvas stays external (runtime npm install).
COPY frontend/src/motion /motion/frontend/src/motion
COPY node/motion-render.ts /motion/node/motion-render.ts
COPY node/motion-render /motion/node/motion-render
# matter-js (слой физики) берётся из зависимостей редактора (/build/node_modules) — та же версия, что в превью.
RUN NODE_PATH=/build/node_modules npx --yes esbuild@0.28.2 /motion/node/motion-render.ts --bundle --platform=node --format=esm \
    --target=node20 --external:@napi-rs/canvas --outfile=/motion/motion-render.mjs --log-level=warning
# 3D scenes (node/scene3d): the three.js engine is bundled into one browser script that the
# headless Chromium renderer loads (node/scene3d/render.mjs); three is a build-time dependency only.
WORKDIR /scene3d
RUN npm init -y >/dev/null && npm install --no-audit --no-fund three@0.185.0 @pixiv/three-vrm@3.5.5 esbuild@0.28.2
COPY node/scene3d/src /scene3d/src
# Плоские экраны 3D (src/ui_flat.ts) рисуются компонентами плоской темы редактора: импорт
# ../../../frontend/src/motion/flat из /scene3d/src указывает в /frontend/src/motion/flat.
COPY frontend/src/motion/flat /frontend/src/motion/flat
RUN npx esbuild /scene3d/src/engine.ts --bundle --format=iife --platform=browser --target=chrome110 --minify     --outfile=/scene3d/dist/scene3d.js --log-level=warning
# VRM-персонажи 3D-серий (node/vrm, app/s3d_render.py): свой бандл; src импортирует ../../scene3d/src, поэтому
# лежит рядом (/vrm/src), а three и three-vrm берутся из /scene3d/node_modules (NODE_PATH).
COPY node/vrm/src /vrm/src
RUN NODE_PATH=/scene3d/node_modules npx esbuild /vrm/src/main.ts --bundle --format=iife --platform=browser --target=chrome110 \
    --minify --outfile=/vrm/dist/vrm.js --log-level=warning
# PO-токены YouTube (bgutil, режим «скрипт»): yt-dlp сам запускает `node build/generate_once.js`
# на каждый токен (app/ytdlp_net.py, BGUTIL_POT_HOME). Версия совпадает с pip-плагином
# bgutil-ytdlp-pot-provider в requirements.txt; tsc — только при сборке, в образ — build/ и
# рабочие node_modules (canvas — готовая сборка под linux-x64, та же база bookworm, что у образа).
# Архив релиза закреплён sha256.
ARG BGUTIL_POT_VERSION=2.0.2
ARG BGUTIL_POT_SHA256=1f2ae9ec39405b8e80397dfc2551f58deed09d8dff4b2b8fbc314df8e091c0a1
ADD --checksum=sha256:${BGUTIL_POT_SHA256} \
    https://github.com/Brainicism/bgutil-ytdlp-pot-provider/archive/refs/tags/${BGUTIL_POT_VERSION}.tar.gz /tmp/bgutil.tar.gz
WORKDIR /bgutil
RUN tar xzf /tmp/bgutil.tar.gz --strip-components=1 && rm /tmp/bgutil.tar.gz \
    && cd server && npm ci --include=dev --no-audit --no-fund && npx tsc \
    && npm prune --omit=dev --no-audit --no-fund
WORKDIR /build

# --- Stage 1b: свободные Linux VST3-плагины (app/audio_plugins.py, docs/audio-plugins.md) ---
# Только готовые сборки с официальных GitHub-релизов, версии и sha256 закреплены; в образ — только *.vst3
# и лицензии (CLAP/LV2/автономные программы не нужны). Плагины грузит pedalboard (pip) без окна.
#  - Surge XT 1.3.4 (GPL-3.0): синтезатор + «Surge XT Effects»;
#  - LSP Plugins 1.2.37 (LGPL-3.0): эквалайзеры, компрессоры, гейты, лимитеры — один бандл на ~200 плагинов;
#  - Dragonfly Reverb 3.2.10 (GPL-3.0): залы, комнаты, пластины, ранние отражения;
#  - Dexed 1.1.1 (GPL-3.0): FM-синтезатор (DX7).
FROM node:24-bookworm-slim AS vst-plugins
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates p7zip-full unzip xz-utils \
    && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:dd431b75f5fa197c4bffa6ca27ca46970f0a94c834119bb1db7decdeec4c28db \
    https://github.com/surge-synthesizer/releases-xt/releases/download/1.3.4/surge-xt-linux-1.3.4-pluginsonly.tar.gz /dl/surge.tar.gz
ADD --checksum=sha256:bbdfbfce4591ea07e7ac9dac0b1aca8ea7ccf9d850aafbf9ac0a347a1340ee55 \
    https://github.com/lsp-plugins/lsp-plugins/releases/download/1.2.37/lsp-plugins-1.2.37-Linux-x86_64.7z /dl/lsp.7z
ADD --checksum=sha256:59f1593120de82e31dd194e2ab1536af14fec2b3ec6ec45abf6d9c8ac02ef430 \
    https://github.com/michaelwillis/dragonfly-reverb/releases/download/3.2.10/dragonfly-reverb-3.2.10-linux-x86_64.tar.xz /dl/dragonfly.tar.xz
ADD --checksum=sha256:54127bb66a88e5dff23001d2c4141b47da233f71290b02be070e3f7326cb7ba6 \
    https://github.com/asb2m10/dexed/releases/download/v1.1.1/Dexed-1.1.1-lnx.zip /dl/dexed.zip
RUN set -eu; mkdir -p /opt/vst3/LICENSES /x; cd /x \
    && mkdir surge && tar xzf /dl/surge.tar.gz -C surge \
    && mv "surge/Surge XT.vst3" "surge/Surge XT Effects.vst3" /opt/vst3/ \
    && 7z x -y -bd /dl/lsp.7z >/dev/null \
    && mv lsp-plugins-*/VST3/lsp-plugins.vst3 /opt/vst3/ \
    && cp lsp-plugins-*/COPYING.LESSER.txt /opt/vst3/LICENSES/lsp-plugins-COPYING.LESSER.txt \
    && cp lsp-plugins-*/COPYING.txt /opt/vst3/LICENSES/lsp-plugins-COPYING.txt \
    && tar xJf /dl/dragonfly.tar.xz \
    && mv dragonfly-reverb-*/*.vst3 /opt/vst3/ \
    && (cp dragonfly-reverb-*/LICENSE /opt/vst3/LICENSES/dragonfly-reverb-LICENSE 2>/dev/null || true) \
    && mkdir dexed && unzip -q /dl/dexed.zip -d dexed \
    && mv dexed/Dexed.vst3 /opt/vst3/ && cp dexed/LICENSE /opt/vst3/LICENSES/dexed-LICENSE \
    && cd / && rm -rf /x /dl && ls -1 /opt/vst3

# --- Stage 2: runtime ---
FROM node:24-bookworm-slim

ARG TIKTOK_UPLOADER_REF=73475dbb67be5d8e5e7181af665fbf7f0db7fff4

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
# libatomic1 — нужна нативной части pedalboard (VST3-хост, app/audio_plugins.py).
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
        libatomic1 \
        libglib2.0-0 \
        python3 \
        python3-pip \
        python3-venv \
        xvfb \
    && rm -rf /var/lib/apt/lists/*

# Content packs for motion layers (Twemoji, stickers, SFX, meme templates) and CC0 3D models for
# node/scene3d (Kenney furniture, Quaternius characters + animations, ~55 MB):
# fetched at build time with pinned versions + sha256 (stdlib-only script, data
# only — nothing downloaded is executed). Placed early and copied alone so the
# layer stays cached until the script itself changes. PACKS_SKIP=imgflip skips
# the meme templates if i.imgflip.com is unreachable from the build network;
# PACKS_SKIP=kenney-furniture,quaternius-characters,quaternius-animations skips the 3D models.
ARG PACKS_SKIP=""
COPY tools/fetch_packs.py /app/tools/fetch_packs.py
RUN python3 /app/tools/fetch_packs.py /app/vendor/packs --skip "${PACKS_SKIP}"
# Background music (CC0, pinned sha256) — own layer: editing the track list
# does not re-download every pack above.
COPY tools/fetch_music.py /app/tools/fetch_music.py
RUN python3 /app/tools/fetch_music.py /app/vendor/packs
# Montage SFX (CC0, pinned sha256): rebuilds the "freesound" pack from the curated
# list in fetch_sfx.py on top of the one above and swaps its packs.json entry —
# editing the sound list does not re-download every pack.
COPY tools/fetch_sfx.py /app/tools/fetch_sfx.py
RUN python3 /app/tools/fetch_sfx.py /app/vendor/packs

RUN python3 -m venv /opt/venv

# Отделение вокала (demucs htdemucs) для текста песни по слогам: app/lyrics_audio.py, «клип на песню». Отдельный venv,
# чтобы torch не спорил с зависимостями сервиса; CPU-сборка torch. Веса (~80 МБ) качаются при первом запуске в том
# данных (/data/torch-models), дальше без сети.
RUN python3 -m venv /opt/demucs \
    && /opt/demucs/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/demucs/bin/pip install --no-cache-dir torch torchaudio \
        --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple \
    && /opt/demucs/bin/pip install --no-cache-dir "demucs==4.1.0" soundfile
ENV DEMUCS_CMD="/opt/demucs/bin/python|-m|demucs" \
    TORCH_HOME=/data/torch-models

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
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
# Fonts for motion layers (OFL, committed to the repo — see vendor/fonts/LICENSES.md).
COPY vendor/fonts /app/vendor/fonts
# Свободные Linux VST3 (стадия vst-plugins выше). Свои плагины — в /data/plugins/vst3; VST3_PATH (через «:») заменяет оба.
COPY --from=vst-plugins /opt/vst3 /opt/vst3

RUN git clone https://github.com/makiisthenes/TiktokAutoUploader.git /opt/TiktokAutoUploader \
    && cd /opt/TiktokAutoUploader \
    && git checkout ${TIKTOK_UPLOADER_REF} \
    && python3 -c "from pathlib import Path; p=Path('/opt/TiktokAutoUploader/tiktok_uploader/tiktok-signature/index.js'); s=p.read_text(); s=s.replace('\"--start-maximized\",', '\"--start-maximized\",\\n    \"--no-sandbox\",\\n    \"--disable-setuid-sandbox\",'); s=s.replace('headless: true,\\n      args:', 'headless: true,\\n      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,\\n      args:'); p.write_text(s)" \
    && cd /opt/TiktokAutoUploader/tiktok_uploader/tiktok-signature \
    && npm install

COPY package.json package-lock.json* /app/
RUN npm install --omit=dev

COPY app /app/app
# Библиотека движений VRM: перенос клипов паков и папки anim_inbox на скелет VRM (app/animlib.sync).
COPY tools/anim_retarget.py tools/anim_library.py /app/tools/
# Шаблоны 3D-серий (app/s3d_templates.py): планы готовых историй Витубики и мем-пилот (читается как текст, не запускается).
COPY tools/vtubika_plans /app/tools/vtubika_plans
COPY tools/meme3d_pilot.py /app/tools/meme3d_pilot.py
# «Клип на песню» (app/music_video_job.py): разбор, план, текстуры и mp4 — этим инструментом; кадры Blender — на
# компьютере с Blender (tools/render_worker.py), в образе его нет.
COPY tools/music_video /app/tools/music_video
# AMV (app/amv_job.py): разбор песни, сцены исходников, план и рендер — пакет tools/amv (python -m tools.amv.make).
COPY tools/amv /app/tools/amv
# Бренд-ассеты (значок Витубики для концовки историй, app/vtubika_endcard.py).
COPY assets /app/assets
# Плейбуки агентов (get_playbook, MCP prompts) читаются с диска — app/playbooks.py.
COPY docs/playbooks /app/docs/playbooks
# Миниатюры 3D-пресетов для пикеров редактора 3D-серии (≈1 МБ, app/s3d_api.py).
COPY docs/3d/img /app/docs/3d/img
COPY node /app/node
COPY tests /app/tests
COPY pytest.ini /app/pytest.ini
COPY --from=frontend-build /build/dist /app/frontend/dist
COPY --from=frontend-build /motion/motion-render.mjs /app/node/motion-render.mjs
COPY --from=frontend-build /scene3d/dist/scene3d.js /app/node/scene3d/dist/scene3d.js
COPY --from=frontend-build /vrm/dist/vrm.js /app/node/vrm/dist/vrm.js
COPY --from=frontend-build /bgutil/server /opt/bgutil-pot/server

RUN mkdir -p /data && chown -R node:node /data /app

EXPOSE 8088
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088"]
