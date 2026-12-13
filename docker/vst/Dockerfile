# Модуль VST: отдельный контейнер с VST3-хостом (pedalboard) и свободными Linux-плагинами (docs/audio-plugins.md).
# Основной образ сервиса его не содержит и не пересобирается из-за плагинов; сервис зовёт модуль по HTTP (VST_URL).
#
# Сборка — из корня репозитория (в контекст уходят только файлы из Dockerfile.dockerignore рядом):
#   docker compose build vst          или    docker build -f docker/vst/Dockerfile -t vvf-vst .
#
# Слои от редких к частым: системные библиотеки → pip → плагины → код (правка app/audio_plugins.py пересобирает
# только последний слой, плагины и pedalboard берутся из кэша).

# --- Стадия 1: свободные Linux VST3-плагины ---
# Только готовые сборки с официальных GitHub-релизов, версии и sha256 закреплены; в образ — только *.vst3
# и лицензии (CLAP/LV2/автономные программы не нужны). Плагины грузит pedalboard без окна.
#  - Surge XT 1.3.4 (GPL-3.0): синтезатор + «Surge XT Effects»;
#  - LSP Plugins 1.2.37 (LGPL-3.0): эквалайзеры, компрессоры, гейты, лимитеры — один бандл на ~200 плагинов;
#  - Dragonfly Reverb 3.2.10 (GPL-3.0): залы, комнаты, пластины, ранние отражения;
#  - Dexed 1.1.1 (GPL-3.0): FM-синтезатор (DX7).
FROM python:3.11-slim-bookworm AS vst-plugins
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

# --- Стадия 2: хост ---
FROM python:3.11-slim-bookworm

# libatomic1 — нативная часть pedalboard. Остальное — то, с чем слинкованы .so плагинов (проверено ldd в образе):
# окна у плагинов нет, но они всё равно требуют при загрузке X11, GL (Dragonfly, LSP), cairo/freetype/fontconfig,
# ALSA (Surge XT, Dexed), libsndfile (LSP). GL-контекст никто не создаёт, поэтому драйверы mesa (dri) с LLVM/z3
# (~160 МБ), которые libgl1 тянет зависимостями, сразу удаляются: нужен только сам libGL.so.1 (libglvnd).
RUN apt-get update     && apt-get install -y --no-install-recommends         libasound2         libatomic1         libcairo2         libfontconfig1         libfreetype6         libgl1         libsndfile1         libx11-6         libxcursor1         libxext6         libxrandr2     && rm -rf /var/lib/apt/lists/* /usr/lib/x86_64-linux-gnu/dri /usr/lib/x86_64-linux-gnu/libLLVM-15.so*         /usr/lib/x86_64-linux-gnu/libz3.so*

COPY docker/vst/requirements.txt /tmp/vst-requirements.txt
RUN pip install --no-cache-dir -r /tmp/vst-requirements.txt && rm /tmp/vst-requirements.txt

COPY --from=vst-plugins /opt/vst3 /opt/vst3

# Код: те же app/audio_plugins.py, audio_song.py, audio_plugin_host.py, что у сервиса (один источник правды), и HTTP-обёртка.
WORKDIR /srv
COPY app/__init__.py app/audio_plugins.py app/audio_plugin_presets.py app/audio_plugin_host.py app/audio_song.py /srv/app/
COPY docker/vst/server.py /srv/server.py

# Плагины образа + свои в общем томе данных; кэш скана/описаний — /data/plugins/cache.
ENV VST3_PATH=/opt/vst3:/data/plugins/vst3 \
    DATA_DIR=/data \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
