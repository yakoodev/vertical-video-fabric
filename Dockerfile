# Образ сервиса = базовый образ (docker/base/Dockerfile: системные пакеты, pip с torch/demucs/whisper, node_modules
# рантайма, паки медиа, модели, шрифты, TikTok-подпись, bgutil) + тонкий слой кода сверху. Обычная сборка не трогает
# pip и паки: собирается фронтенд и копируются app/, node/, tools/, docs. Базу собирают отдельно и редко —
# docs/deploy.md, раздел «Базовый образ». Нет базы локально — сборка упадёт на FROM (тянуть её неоткуда).
ARG BASE_IMAGE=vertical-video-fabric-base:latest

# --- Stage 1: build the React SPA (only dist/ is copied into the final image) ---
FROM node:24-bookworm-slim AS frontend-build
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
# 3D scenes (node/scene3d): the three.js engine is bundled into one browser script that the
# headless Chromium renderer loads (node/scene3d/render.mjs); three is a build-time dependency only.
# Ставится до COPY frontend: правка фронтенда не перекачивает three/esbuild.
WORKDIR /scene3d
RUN npm init -y >/dev/null && npm install --no-audit --no-fund three@0.185.0 @pixiv/three-vrm@3.5.5 esbuild@0.28.2
WORKDIR /build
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
WORKDIR /scene3d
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
WORKDIR /build

# --- Stage 2: runtime = база + код ---
# Владелец node:node — как прежний chown -R /app в конце образа (контейнер работает от root, USER не меняем).
# Порядок — от редких правок к частым: app/ последним.
FROM ${BASE_IMAGE}
WORKDIR /app
# Бренд-ассеты (значок Витубики для концовки историй, app/vtubika_endcard.py).
COPY --chown=node:node assets /app/assets
# Миниатюры 3D-пресетов для пикеров редактора 3D-серии (≈1 МБ, app/s3d_api.py).
COPY --chown=node:node docs/3d/img /app/docs/3d/img
# Плейбуки агентов (get_playbook, MCP prompts) читаются с диска — app/playbooks.py.
COPY --chown=node:node docs/playbooks /app/docs/playbooks
# Библиотека движений VRM: перенос клипов паков и папки anim_inbox на скелет VRM (app/animlib.sync).
COPY --chown=node:node tools/anim_retarget.py tools/anim_library.py /app/tools/
# Шаблоны 3D-серий (app/s3d_templates.py): планы готовых историй Витубики и мем-пилот (читается как текст, не запускается).
COPY --chown=node:node tools/vtubika_plans /app/tools/vtubika_plans
COPY --chown=node:node tools/meme3d_pilot.py /app/tools/meme3d_pilot.py
# «Клип на песню» (app/music_video_job.py): разбор, план, текстуры и mp4 — этим инструментом; кадры Blender — на
# компьютере с Blender (tools/render_worker.py), в образе его нет.
COPY --chown=node:node tools/music_video /app/tools/music_video
# AMV (app/amv_job.py): разбор песни, сцены исходников, план и рендер — пакет tools/amv (python -m tools.amv.make).
COPY --chown=node:node tools/amv /app/tools/amv
COPY --chown=node:node pytest.ini /app/pytest.ini
COPY --chown=node:node tests /app/tests
# node/ без node_modules (.dockerignore): зависимости рантайма — /app/node_modules из базы.
COPY --chown=node:node node /app/node
# Бандлы стадии фронтенда — после node/, поверх одноимённых файлов из репозитория.
COPY --chown=node:node --from=frontend-build /motion/motion-render.mjs /app/node/motion-render.mjs
COPY --chown=node:node --from=frontend-build /scene3d/dist/scene3d.js /app/node/scene3d/dist/scene3d.js
COPY --chown=node:node --from=frontend-build /vrm/dist/vrm.js /app/node/vrm/dist/vrm.js
COPY --chown=node:node --from=frontend-build /build/dist /app/frontend/dist
COPY --chown=node:node app /app/app

EXPOSE 8088
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088"]
