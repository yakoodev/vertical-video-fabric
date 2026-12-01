# Авторство и лицензии: модели медиа-инструментов

Модуль «Медиа-инструменты» (`app/modules.py` → `media_tools`): плавное слоу, фон без зелёнки, стереть надпись.
Идея — разбор SD.Next (docs/research/repos-2026-12-01.md, § 4): берём не сервис, а три приёма на локальных моделях.
Все веса — только под MIT или Apache-2.0; лицензии сверены по карточкам моделей и LICENSE репозиториев 01.12.2026.
Веса скачаны только с Hugging Face (официальные репозитории авторов или их сборки ONNX), контрольные суммы совпали с
LFS-суммами Hugging Face.

Код: `app/media_models.py` (где лежат веса, загрузка, сессия ONNX), `app/media_slowmo.py`, `app/media_cutout.py`,
`app/media_erase.py`, инструменты — `app/media_tools.py`, сборка ONNX RIFE — `tools/export_rife_onnx.py`.

| Модель | Лицензия | Файл | Размер | sha256 |
| --- | --- | --- | --- | --- |
| RIFE v4.26 (Practical-RIFE) | MIT | `rife/rife_v4.26.onnx` | 21.7 МБ | `63aa3ae85529fbfeb2a5fab4b6c286dd6e3bf776e88036eea8fecc83248380b0` |
| BiRefNet lite, вход 512 | MIT | `birefnet/BiRefNet_lite_512.onnx` | 183 МБ | `1cb0fb360dadd15af77c639085d77a9df67db0c64315560c3de005f676345ac2` |
| LaMa (big-lama), OpenCV Zoo | Apache-2.0 | `lama/inpainting_lama_2025jan.onnx` | 88.3 МБ | `7df918ac3921d3daf0aae1d219776cf0dc4e4935f035af81841b40adcf74fdf2` |

Всего ≈ 293 МБ (плюс архив весов RIFE 21.8 МБ, из которого собран ONNX). На ПК владельца — `D:\vvf-offload\models\`.

## RIFE v4.26 — MIT

- Проект: Practical-RIFE, автор hzwer (Huang Zhewei), https://github.com/hzwer/Practical-RIFE, статья
  arXiv:2011.06294.

  > MIT License
  >
  > Copyright (c) 2021 hzwer

  README проекта о весах: «The content of these links is under the same MIT license as this project».
- Веса: https://huggingface.co/hzwer/RIFE — репозиторий автора, файл `RIFEv4.26_0921.zip`
  (sha256 `1fa9b9cda3d9b8c3e301359e2595960902f97bf926c08598b0e9957a3f3f760e`), внутри `flownet.pkl`.
- Изменения: ONNX собран нашим скриптом `tools/export_rife_onnx.py` — архитектура IFNet переписана из официального
  `IFNet_HDv3.py` только для вывода (без ветки обучения `teacher`/`caltime`, `warp` без кэша сетки), веса не менялись,
  загрузка `weights_only=True`. Сборка воспроизводима: тот же sha256 при повторном экспорте (torch 2.11, opset 17).
- Не на Hugging Face в виде ONNX — поэтому сам не качается: файл кладётся руками (ниже «Docker»).

## BiRefNet lite — MIT

- Проект: BiRefNet, Peng Zheng и соавторы, https://github.com/ZhengPeng7/BiRefNet; веса
  https://huggingface.co/ZhengPeng7/BiRefNet_lite (MIT).

  > MIT License
  >
  > Copyright (c) 2024 ZhengPeng
  > Copyright (c) 2026 Studio Ludens V.O.F.

- Сборка: https://huggingface.co/studioludens/birefnet-lite-512 (MIT, base_model ZhengPeng7/BiRefNet_lite), ревизия
  `962e67969ec6acec9c19fab76acee4f5e22e990c`, файл `onnx/model.onnx` — ONNX той же модели со входом 512×512.
- Почему не 1024: сборка `onnx-community/BiRefNet_lite-ONNX` (тоже MIT) на CPU держала пик ~6 ГБ памяти (замер
  01.12) — больше лимита контейнера 6 ГБ; 512-я — ~1.7 ГБ, качество края хватает для стикеров и вставок.
- Не взято: BRIA RMBG 1.4 / 2.0 — некоммерческая лицензия.

## LaMa (big-lama) — Apache-2.0

- Проект: LaMa, Samsung AI (advimman), https://github.com/advimman/lama — Apache License 2.0
  (https://www.apache.org/licenses/LICENSE-2.0).
- Сборка: OpenCV Zoo, https://huggingface.co/opencv/inpainting_lama, ревизия
  `aee6d22f0a13e5e35af1c9a1c3afd62841fc6f3f`, файл `inpainting_lama_2025jan.onnx`; README: «All files in this
  directory are licensed under Apache License», источник ONNX — Carve/LaMa-ONNX (Apache-2.0, порт big-lama).
- Особенность: веса квантованы (88 МБ вместо 198) — CUDA-провайдер onnxruntime её не исполняет, поэтому LaMa всегда
  на CPU (`ModelSpec.gpu=False`).
- Ограничение использования (наше правило): только свои материалы — чистка своих обложек и стоп-кадров.

## Распознавание текста

OCR в сервисе нет (references_analyze.py так и пишет), поэтому `erase_region(auto_text)` ищет надписи эвристикой
OpenCV (градиент + Оцу + слияние в строки) — без моделей и без новых лицензий.

## Где сервис ищет веса

По порядку: `MEDIA_MODELS_DIR` → `DATA_DIR/media-models` (в контейнере `/data/media-models`) →
`D:/vvf-offload/models`. Внутри — `rife/`, `birefnet/`, `lama/` с именами файлов из таблицы. BiRefNet и LaMa при
первом вызове качаются с Hugging Face в первый каталог (ревизия и sha256 закреплены): напрямую, а если не вышло —
через прокси загрузок сервиса (`proxy_config.download_proxy()`; адрес прокси в лог не пишется). `MEDIA_MODELS_DOWNLOAD=0`
— не качать. Статус — инструмент `media_job_status` без аргументов.

## Docker

docker-compose и образ не менялись. Два способа дать контейнеру модели:

1. **Скопировать в том данных** (переживает перезапуск, том `vv-fabric-data` уже смонтирован в `/data`):

   ```powershell
   docker exec vertical-video-fabric-app-1 mkdir -p /data/media-models/rife /data/media-models/birefnet /data/media-models/lama
   docker cp D:\vvf-offload\models\rife\rife_v4.26.onnx vertical-video-fabric-app-1:/data/media-models/rife/
   docker cp D:\vvf-offload\models\birefnet\BiRefNet_lite_512.onnx vertical-video-fabric-app-1:/data/media-models/birefnet/
   docker cp D:\vvf-offload\models\lama\inpainting_lama_2025jan.onnx vertical-video-fabric-app-1:/data/media-models/lama/
   ```

   BiRefNet и LaMa можно не копировать — скачаются сами при первом вызове; RIFE — только так (или вариант 2).
2. **Смонтировать каталог с ПК** (только для чтения) — строка в `docker-compose.yml` у сервиса `app`:

   ```yaml
       volumes:
         - vv-fabric-data:/data
         - D:/vvf-offload/models:/models:ro
       environment:
         MEDIA_MODELS_DIR: /models
   ```

   Тогда загрузка с Hugging Face внутрь не нужна (и не сработает на `:ro` — файлы уже есть).

В образе уже есть onnxruntime (CPU), numpy, OpenCV, Pillow, ffmpeg с libvpx-vp9 — новых зависимостей нет. GPU в
контейнере нет: всё на CPU, лимит памяти 6 ГБ — пик самой тяжёлой модели (BiRefNet) ~1.7 ГБ, модели по одной.
