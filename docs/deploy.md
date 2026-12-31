# Выкладка: сборка образа

Образ сервиса собирается из двух частей:

* **база** — `docker/base/Dockerfile`, образ `vertical-video-fabric-base:<ГГГГММДД>-<хэш>` (+ `:latest`). Всё тяжёлое и
  редкое: apt (chromium, ffmpeg, aria2, xvfb), venv сервиса с `requirements.txt` (faster-whisper и др.), отдельный venv
  demucs с CPU-torch, node_modules рантайма (`package.json`), паки медиа (`tools/fetch_packs.py`, `fetch_music.py`,
  `fetch_sfx.py`), модели автофокуса, шрифты, TikTok-подпись, bgutil (PO-токены YouTube);
* **верх** — корневой `Dockerfile`: `FROM ${BASE_IMAGE}` + стадия `frontend-build` (SPA, бандлы motion/scene3d/vrm) +
  код: `app/`, `node/`, нужные `tools/`, `docs/playbooks`, `docs/3d/img`, `assets/`, `tests/`.

Правка кода пересобирает только верх: фронтенд и копирование файлов, без pip, torch и паков.

## Базовый образ

### Когда пересобирать

База устаревает, только когда меняется что-то из её входов:

* `requirements.txt` и `package.json` / `package-lock.json`;
* `tools/fetch_packs.py`, `fetch_music.py`, `fetch_sfx.py`, то есть список паков;
* `vendor/*.onnx`, `vendor/fonts/`;
* сам `docker/base/Dockerfile`;
* значение `PACKS_SKIP`.

Хэш этих входов считает `docker/base/tag.py`. Он сам читает COPY-строки базового Dockerfile, поэтому новый вход
учитывается без правки скрипта. Хэш пишется в тег и в метку образа `vvf.base.inputs`. Проверка без сборки
(выполняет только `docker image inspect`):

```powershell
$pskip = "imgflip,kenney-particles,kenney-impact,kenney-interface,kenney-ui"   # как при сборке базы
python docker/base/tag.py --packs-skip $pskip --check vertical-video-fabric-base:latest
# «актуальна» → собирать только верх; «УСТАРЕЛА» → пересобрать базу (ниже)
```

Код `app/`, `node/`, `frontend/`, `tools/` (кроме трёх fetch-скриптов) во входы базы не входит. В контекст базы уходят
только файлы из `docker/base/Dockerfile.dockerignore`. Новый `COPY` в базе нужно добавить туда же; это проверяет
`tests/test_docker_base.py`.

### Сборка базы (один раз, сразу после перезагрузки ПК)

Собирать на свежезагруженной машине: другие тяжёлые процессы не запущены, у WSL есть запас памяти. Docker при
этом не перезапускать. Команды PowerShell, из папки с кодом релиза (worktree, из которого выкатываем):

```powershell
# Паки, которые с этого ПК не скачать, кладёт шаг packs_ctx (ниже). При сборке их пропускаем, чтобы не ждать таймаутов.
$pskip = "imgflip,kenney-particles,kenney-impact,kenney-interface,kenney-ui"
$hash  = python docker/base/tag.py --hash --packs-skip $pskip
$tag   = python docker/base/tag.py --packs-skip $pskip        # vertical-video-fabric-base:<дата>-<хэш>

# 1. База без недоступных паков. Лог в файл; смотреть код возврата, не пропускать вывод через tail.
docker build --progress plain -f docker/base/Dockerfile `
  --build-arg "PACKS_SKIP=$pskip" --build-arg "BASE_INPUTS=$hash" `
  -t vertical-video-fabric-base:raw . > D:\vvf-offload\tmp\base_build.log 2>&1; $LASTEXITCODE

# 2. Недоступные паки (kenney-*, imgflip) из D:\vvf-offload\packs_ctx — один раз в базу, а не в каждый образ сервиса.
docker build --progress plain -f D:\vvf-offload\packs_ctx\Dockerfile --build-arg FROM_IMAGE=vertical-video-fabric-base:raw `
  -t $tag D:\vvf-offload\packs_ctx > D:\vvf-offload\tmp\base_packs.log 2>&1; $LASTEXITCODE
docker tag $tag vertical-video-fabric-base:latest

# 3. Проверка: метка совпадает с входами, паки на месте.
python docker/base/tag.py --packs-skip $pskip --check vertical-video-fabric-base:latest
docker run --rm --entrypoint python vertical-video-fabric-base:latest -c "import json; print(len(json.load(open('/app/vendor/packs/packs.json'))['packs']), 'паков')"
```

Если BuildKit упал с `EOF` или `rpc error`, сначала проверить образ (`docker image inspect`, файл внутри): по опыту
13.12 образ бывает собран и помечен тегом, несмотря на ошибку. Повторная сборка берёт готовые слои из кэша и
продолжает с упавшего шага. Torch вынесен в отдельный слой как раз для этого.

### Сборка сервиса поверх базы (обычная выкладка)

```powershell
# в worktree с кодом релиза; X — следующая буква/метка; $pskip — как при сборке базы
python docker/base/tag.py --packs-skip $pskip --check vertical-video-fabric-base:latest   # должно быть «актуальна»
docker build --progress plain --build-arg BASE_IMAGE=vertical-video-fabric-base:latest `
  -t vertical-video-fabric-app:fabric2X . > D:\vvf-offload\tmp\build.log 2>&1; $LASTEXITCODE
docker tag vertical-video-fabric-app:fabric2X vertical-video-fabric-app:latest
# из основной папки репозитория (compose-проект vertical-video-fabric):
docker compose up -d --no-build app
```

Шаг `packs_ctx` после этого не нужен: паки уже лежат в базе. `docker compose build app` тоже работает: аргумент
`BASE_IMAGE` берётся из `.env` или окружения, по умолчанию `vertical-video-fabric-base:latest`. Но имя образа compose
выводит из имени папки, поэтому из worktree надёжнее явный `docker build -t`. Если базы нет локально, сборка падает
на `FROM` с `pull access denied`: базу не тянут из реестра, её собирают (см. выше).

Остальные шаги выкладки прежние: копия базы данных до выкладки, проверка синтаксиса под Python образа (3.11), 401 на
`/api/sources`, `resolve_pack_ref` в контейнере.

### TinyASR

Быстрый распознаватель русской речи (`app/tiny_asr.py`) ждёт в образе `/opt/tinyasr`: программу, две модели и лицензии.
В git их нет, они лежат в `D:\vvf-offload\tinyasr\deploy` той же раскладкой. Нет папки в образе — сервис пишет в лог
предупреждение и распознаёт Whisper. В корневой `Dockerfile` шаг не добавлен: `COPY` отсутствующей папки роняет сборку.

```powershell
"FROM vertical-video-fabric-app:<собранный>`nCOPY --chmod=755 opt/tinyasr /opt/tinyasr" |
  docker build -t vertical-video-fabric-app:<новый> -f - D:\vvf-offload\tinyasr\deploy
```

Этот слой нужен после каждой сборки верха: он ложится на образ сервиса, а не на базу. Чтобы не повторять, те же строки
один раз положить на базу (как `packs_ctx`). Выключить без сборки: `TINYASR=0`; потоки: `TINYASR_THREADS` (4).

### Память при сборке

На этом ПК 31 ГБ, свободно часто 2–5 ГБ. Прежняя единая сборка роняла BuildKit (`EOF`) на тяжёлом pip. Что сделано:

* в базе одна стадия, поэтому тяжёлые RUN идут строго по очереди: BuildKit параллелит только независимые стадии;
* `pip install --no-cache-dir --progress-bar off` везде. Torch с torchaudio идут отдельным слоем, demucs отдельным,
  `requirements.txt` отдельным;
* `MAKEFLAGS=-j2` и `CMAKE_BUILD_PARALLEL_LEVEL=2` (ARG, только на время сборки) на случай, если колесо соберётся из
  исходников;
* `npm cache clean --force` после каждого npm-шага базы;
* chown делается не `chown -R /app` в конце (тот дублировал паки и node_modules в новом слое), а сразу: `COPY --chown`
  и `USER node` на шагах, которые пишут в `/app`. Контейнер, как и раньше, работает от root;
* в верхней сборке параллельно идут только стадия фронтенда (npm и vite) и лёгкие COPY.

**Потолок параллелизма BuildKit (`max-parallelism`).** Встроенный сборщик Docker Desktop (`desktop-linux`, драйвер
`docker`) не читает `buildkitd.toml`. Наши Dockerfile написаны так, что потолок для него не нужен. Если база всё
равно падает по памяти, собрать её отдельным сборщиком с лимитами:

```toml
# D:\vvf-offload\buildkitd.toml
[worker.oci]
  max-parallelism = 1
```

```powershell
docker buildx create --name vvf-lowmem --driver docker-container `
  --driver-opt memory=8g --driver-opt memory-swap=8g --buildkitd-config D:\vvf-offload\buildkitd.toml
docker build --builder vvf-lowmem --load --progress plain -f docker/base/Dockerfile `
  --build-arg "PACKS_SKIP=$pskip" --build-arg "BASE_INPUTS=$hash" -t vertical-video-fabric-base:raw .
```

У сборщика `docker-container` есть ограничения:

* у него свой кэш;
* локальные образы ему не видны, поэтому верх (`FROM vertical-video-fabric-base`) и шаг `packs_ctx` собирать обычным
  сборщиком;
* `--load` копирует готовую базу в Docker: нужен запас диска размером с образ.

## Тонкий слой (пока база не собрана)

Это обходной рецепт с 13.12: полная сборка падала, и выкатывали так. Новый код кладётся поверх предыдущего образа
сервиса, pip и паки не трогаются. Подходит, только если не менялись `requirements.txt`, `package.json`, fetch-скрипты,
`assets/`, `docs/3d/img`, `tools/` и `tests/`: их тонкий слой не обновляет.

```powershell
# 1. Стадия фронтенда из worktree релиза (SPA + бандлы motion/scene3d/vrm)
docker build --target frontend-build -t vvf-fe:<метка> .

# 2. Контекст вне репозитория: корневой .dockerignore выкидывает dist
$ctx = "D:\vvf-offload\tmp\thinctx-<метка>"            # пример: D:\vvf-offload\tmp\thinctx-1312
robocopy app  "$ctx\app"  /MIR /XD __pycache__ .pytest_cache
robocopy node "$ctx\node" /MIR /XD node_modules dist __pycache__
robocopy docs\playbooks "$ctx\playbooks" /MIR
```

`$ctx\Dockerfile`:

```dockerfile
FROM vertical-video-fabric-app:<предыдущий>
COPY node /app/node
COPY playbooks /app/docs/playbooks
COPY --from=vvf-fe:<метка> /build/dist /app/frontend/dist
COPY --from=vvf-fe:<метка> /motion/motion-render.mjs /app/node/motion-render.mjs
COPY --from=vvf-fe:<метка> /scene3d/dist/scene3d.js /app/node/scene3d/dist/scene3d.js
COPY --from=vvf-fe:<метка> /vrm/dist/vrm.js /app/node/vrm/dist/vrm.js
COPY app /app/app
RUN chown -R node:node /app/app /app/frontend/dist /app/node /app/docs/playbooks
```

```powershell
docker build --progress plain -t vertical-video-fabric-app:<новый> $ctx
docker tag vertical-video-fabric-app:<новый> vertical-video-fabric-app:latest
docker compose up -d --no-build app        # из основной папки
```

Важно:

* `USER` не добавлять: образ работает от root;
* `node/` копировать обязательно, без `node_modules`. Раньше слой его пропускал и терял `node/scene3d/render.mjs`;
* `docs/playbooks` тоже обязательно: без неё теряется `gauntlet.md`.

После сборки базы тонкий слой не нужен: обычная сборка верха стоит столько же.

## Куда переехало каждое действие прежнего Dockerfile

Прежний единый `Dockerfile` (до разделения, 176 строк) разобран построчно. Ничего не потеряно, итоговая файловая система
та же. Тест `tests/test_docker_base.py::test_every_old_destination_lands_in_base_or_top` сверяет пути назначения.

| Прежний шаг (стадия) | Теперь | Отличие |
|---|---|---|
| `frontend-build`: `COPY frontend/package*.json` + `npm install` | верх, `frontend-build` | — |
| `frontend-build`: `npm install three three-vrm esbuild` в `/scene3d` | верх, `frontend-build` | стоит до `COPY frontend`: правка фронтенда не перекачивает three |
| `frontend-build`: `COPY frontend` + `npm run build` → `/build/dist` | верх, `frontend-build` | — |
| `frontend-build`: бандл motion (`COPY frontend/src/motion`, `node/motion-render*`, esbuild) | верх, `frontend-build` | — |
| `frontend-build`: `COPY node/scene3d/src`, `frontend/src/motion/flat`, esbuild scene3d | верх, `frontend-build` | — |
| `frontend-build`: `COPY node/vrm/src`, esbuild vrm | верх, `frontend-build` | — |
| `frontend-build`: `ADD` bgutil (sha256) + `npm ci`, `tsc`, `prune` | **база** → `/opt/bgutil-pot/server` | версия связана с `requirements.txt`; строится в `/tmp`, в образ идёт только `server/`, как раньше |
| `ARG TIKTOK_UPLOADER_REF`, `ENV` (PYTHONUNBUFFERED … BGUTIL_POT_HOME) | база | наследуются верхом |
| `WORKDIR /app` | база и верх | — |
| `apt-get install` aria2 … xvfb | база | — |
| `ARG PACKS_SKIP` + `COPY tools/fetch_packs.py` + `RUN fetch_packs` | база | от пользователя node; `PACKS_SKIP` входит в хэш тега |
| `COPY tools/fetch_music.py` + `RUN` | база | от node |
| `COPY tools/fetch_sfx.py` + `RUN` | база | от node |
| `python3 -m venv /opt/venv` | база | — |
| venv `/opt/demucs`: pip, torch+torchaudio (CPU), demucs 4.1.0 + soundfile (один RUN) | база, **три слоя** | torch отдельно; `--progress-bar off` |
| `ENV DEMUCS_CMD, TORCH_HOME` | база | — |
| `COPY requirements.txt` + `pip install -r` | база | `--progress-bar off` |
| `ENV YUNET_MODEL, YOLOX_MODEL` + `COPY vendor/*.onnx /opt/models/` | база | — |
| `COPY vendor/fonts /app/vendor/fonts` | база, последним слоем | новый шрифт пересобирает только этот слой |
| `git clone TiktokAutoUploader` + патч + `npm install` | база | + `npm cache clean` |
| `COPY package.json package-lock.json*` + `npm install --omit=dev` | база | от node, + `npm cache clean` |
| `COPY app` | верх | последним |
| `COPY tools/anim_retarget.py tools/anim_library.py` | верх | — |
| `COPY tools/vtubika_plans`, `tools/meme3d_pilot.py` | верх | — |
| `COPY tools/music_video`, `tools/amv` | верх | — |
| `COPY assets` | верх | — |
| `COPY docs/playbooks`, `docs/3d/img` | верх | — |
| `COPY node`, `tests`, `pytest.ini` | верх | — |
| `COPY --from=frontend-build` dist, motion-render.mjs, scene3d.js, vrm.js | верх | после `COPY node`, как раньше |
| `COPY --from=frontend-build /bgutil/server /opt/bgutil-pot/server` | база (см. bgutil выше) | — |
| `RUN mkdir -p /data && chown -R node:node /data /app` | база: `mkdir` и `chown` пустых `/app`, `/data`; дальше `COPY --chown` и `USER node` | без копии всего `/app` в новом слое |
| `EXPOSE 8088`, `CMD uvicorn …` | верх | — |

Мелочи, которые отличаются от прежнего образа:

* npm-кэш (`/root/.npm`) в образ больше не попадает;
* родительские каталоги, которые создаёт `COPY --chown`, могут принадлежать root (`/app/docs`, `/app/docs/3d`). Раньше
  `chown -R` отдавал их node. Контейнер работает от root, поэтому на работу это не влияет.
