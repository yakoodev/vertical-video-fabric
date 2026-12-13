# Авторство: VST-плагины и аудиохост

Что лежит в Docker-образе модуля VST (docker/vst/Dockerfile, сервис `vst`) для «Эффектов VST» и «Нот» (docs/audio-plugins.md), откуда взято и на какой лицензии.
Плагины используются внутри сервиса (обработка на сервере), образ наружу не раздаётся. Тексты лицензий лежат в
образе в `/opt/vst3/LICENSES/`. AGPL и закрытых плагинов в образе нет — это правило, не нарушать при добавлении.

| Что | Версия | Лицензия | Откуда (официальный релиз) |
|---|---|---|---|
| pedalboard (VST3-хост, Spotify) | 0.9.26 | GPL-3.0 | PyPI `pedalboard`, https://github.com/spotify/pedalboard |
| Surge XT, Surge XT Effects | 1.3.4 | GPL-3.0 | https://github.com/surge-synthesizer/releases-xt/releases/tag/1.3.4 (`surge-xt-linux-1.3.4-pluginsonly.tar.gz`) |
| LSP Plugins (VST3) | 1.2.37 | LGPL-3.0 | https://github.com/lsp-plugins/lsp-plugins/releases/tag/1.2.37 (`lsp-plugins-1.2.37-Linux-x86_64.7z`, из него только VST3) |
| Dragonfly Reverb (Hall, Room, Plate, Early Reflections) | 3.2.10 | GPL-3.0 | https://github.com/michaelwillis/dragonfly-reverb/releases/tag/3.2.10 |
| Dexed (FM-синт) | 1.1.1 | GPL-3.0 | https://github.com/asb2m10/dexed/releases/tag/v1.1.1 |

Контрольные суммы архивов (sha256) записаны в docker/vst/Dockerfile (`ADD --checksum`, стадия `vst-plugins`).

Изменений в плагинах нет: бандлы `.vst3` распакованы как есть, лишнее (LV2, CLAP, LADSPA, standalone) не копируется.
Встроенные эффекты (`builtin:*`) — классы pedalboard (на основе JUCE, GPL-3.0); `builtin:RingMod` и
`builtin:Drums` — наш код в `app/audio_plugins.py`.
