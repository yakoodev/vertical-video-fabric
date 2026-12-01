"""Локальные модели медиа-инструментов (модуль «Медиа-инструменты», app/media_tools.py).

Три модели ONNX, все под разрешающими лицензиями (docs/NOTICE-media.md):

* ``rife`` — RIFE v4.26 (Practical-RIFE, MIT): дорисовка промежуточных кадров для плавного слоу;
* ``birefnet`` — BiRefNet lite (MIT): маска объекта — вырезать фон без зелёнки;
* ``lama`` — LaMa (big-lama, Apache-2.0, сборка OpenCV Zoo): дорисовать стёртую надпись или логотип.

Где лежат веса: ``MEDIA_MODELS_DIR`` (если задан), потом ``DATA_DIR/media-models`` (в контейнере
``/data/media-models``), потом ``D:/vvf-offload/models`` (ПК владельца). Внутри — ``rife/``, ``birefnet/``,
``lama/``. BiRefNet и LaMa скачиваются с Hugging Face при первом вызове (ревизия и sha256 закреплены; напрямую, а если
сеть режет — через прокси загрузок сервиса). RIFE на Hugging Face лежит весами PyTorch: ONNX собирается один раз
скриптом ``tools/export_rife_onnx.py`` на машине с torch и кладётся в ``rife/`` руками (docs/NOTICE-media.md).

Память (ПК общий, 31 ГБ): модель грузится лениво, на время одной задачи, по одной за раз (``session``), и сразу
выгружается; задача стоит в общей очереди тяжёлых задач (app/heavy_queue.py) со своей оценкой памяти.
"""

from __future__ import annotations

import contextlib
import gc
import hashlib
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

_log = logging.getLogger(__name__)

ENV_DIR = "MEDIA_MODELS_DIR"
ENV_THREADS = "MEDIA_MODELS_THREADS"
ENV_GPU = "MEDIA_MODELS_GPU"
ENV_TIMEOUT = "MEDIA_JOB_TIMEOUT_SEC"
ENV_DOWNLOAD = "MEDIA_MODELS_DOWNLOAD"
HOST_DIR = Path("D:/vvf-offload/models")
DEFAULT_TIMEOUT_SEC = 1800.0
DOWNLOAD_TIMEOUT_SEC = 900.0


class MediaModelError(RuntimeError):
    """Модель не нашлась/не скачалась или задача вышла за пределы. RuntimeError — инструмент покажет текст как есть."""


class MediaTimeout(MediaModelError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str
    file: str  # путь внутри каталога моделей
    licence: str
    source: str  # откуда веса (для людей)
    size_mb: float
    need_mb: float  # оценка памяти задачи для сторожа памяти
    repo: str = ""  # Hugging Face: откуда качать при первом вызове ("" — не качается)
    revision: str = ""
    remote: str = ""
    sha256: str = ""
    gpu: bool = True  # можно ли на CUDA (сборка LaMa из OpenCV Zoo квантована — CUDA её не исполняет)


MODELS: dict[str, ModelSpec] = {
    "rife": ModelSpec(
        "rife", "RIFE v4.26 (Practical-RIFE)", "rife/rife_v4.26.onnx", "MIT",
        "https://huggingface.co/hzwer/RIFE (RIFEv4.26_0921.zip, автор RIFE) → ONNX: tools/export_rife_onnx.py",
        size_mb=21.7, need_mb=2500,
    ),
    # Вход 512×512, а не 1024: та же BiRefNet lite, но пик памяти ~1.7 ГБ вместо ~6 ГБ (замер 01.12) — 1024-я сборка
    # (onnx-community/BiRefNet_lite-ONNX) не влезает в лимит контейнера 6 ГБ рядом с сервисом.
    "birefnet": ModelSpec(
        "birefnet", "BiRefNet lite 512", "birefnet/BiRefNet_lite_512.onnx", "MIT",
        "https://huggingface.co/studioludens/birefnet-lite-512 (ONNX 512×512 из ZhengPeng7/BiRefNet_lite)",
        size_mb=183.0, need_mb=2200, repo="studioludens/birefnet-lite-512",
        revision="962e67969ec6acec9c19fab76acee4f5e22e990c",
        remote="onnx/model.onnx", sha256="1cb0fb360dadd15af77c639085d77a9df67db0c64315560c3de005f676345ac2",
    ),
    "lama": ModelSpec(
        "lama", "LaMa (big-lama, OpenCV Zoo)", "lama/inpainting_lama_2025jan.onnx", "Apache-2.0",
        "https://huggingface.co/opencv/inpainting_lama (OpenCV Zoo, из advimman/lama)",
        size_mb=88.3, need_mb=2000, repo="opencv/inpainting_lama",
        revision="aee6d22f0a13e5e35af1c9a1c3afd62841fc6f3f", remote="inpainting_lama_2025jan.onnx",
        sha256="7df918ac3921d3daf0aae1d219776cf0dc4e4935f035af81841b40adcf74fdf2", gpu=False,
    ),
}

_JOB_LOCK = threading.Lock()  # одна модель в памяти за раз на весь процесс
_DOWNLOAD_LOCK = threading.Lock()


def models_dirs() -> list[Path]:
    """Где искать веса, по порядку. Первый — куда качать."""
    out: list[Path] = []
    custom = (os.environ.get(ENV_DIR) or "").strip()
    if custom:
        out.append(Path(custom))
    try:
        from app.settings import settings

        out.append(settings.data_dir / "media-models")
    except Exception:  # noqa: BLE001 - без настроек (скрипт) — только явные каталоги
        pass
    out.append(HOST_DIR)
    seen: list[Path] = []
    for path in out:
        if path not in seen:
            seen.append(path)
    return seen


def find(model_id: str) -> Path | None:
    spec = MODELS[model_id]
    for folder in models_dirs():
        path = folder / spec.file
        try:
            if path.is_file() and path.stat().st_size > 1024 * 1024:
                return path
        except OSError:
            continue
    return None


def _download_allowed() -> bool:
    return (os.environ.get(ENV_DOWNLOAD) or "1").strip().lower() not in {"0", "false", "no", "off"}


def missing_text(model_id: str) -> str:
    spec = MODELS[model_id]
    where = " или ".join(str(d / spec.file) for d in models_dirs()[:2])
    if spec.repo:
        return (f"нет модели {spec.name} ({spec.licence}): она скачивается при первом вызове с Hugging Face "
                f"({spec.size_mb:.0f} МБ), но не скачалась — положи файл в {where}")
    return (f"нет модели {spec.name} ({spec.licence}): положи {Path(spec.file).name} в {where} — ONNX собирается из "
            "официальных весов скриптом tools/export_rife_onnx.py (docs/NOTICE-media.md)")


def _fetch(url: str, dest: Path, spec: ModelSpec, proxy: str = "") -> None:
    handlers: list[Any] = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": "vvf-media-models/1"})
    digest = hashlib.sha256()
    limit = int(spec.size_mb * 1.2 * 1024 * 1024) + 1024 * 1024
    got = 0
    started = time.monotonic()
    with opener.open(req, timeout=60) as resp, dest.open("wb") as fh:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            got += len(chunk)
            if got > limit:
                raise MediaModelError(f"{spec.name}: файл больше ожидаемого ({got >> 20} МБ) — остановил загрузку")
            if time.monotonic() - started > DOWNLOAD_TIMEOUT_SEC:
                raise MediaModelError(f"{spec.name}: загрузка дольше {DOWNLOAD_TIMEOUT_SEC / 60:.0f} мин — остановил")
            digest.update(chunk)
            fh.write(chunk)
    if spec.sha256 and digest.hexdigest() != spec.sha256:
        raise MediaModelError(f"{spec.name}: контрольная сумма не совпала — файл не тот, удалил")


def download(model_id: str) -> Path:
    """Скачать закреплённую ревизию с Hugging Face (напрямую, потом через прокси загрузок сервиса)."""
    spec = MODELS[model_id]
    if not spec.repo:
        raise MediaModelError(missing_text(model_id))
    if not _download_allowed():
        raise MediaModelError(missing_text(model_id) + f" (загрузка выключена: {ENV_DOWNLOAD}=0)")
    folder = models_dirs()[0]
    dest = folder / spec.file
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    url = f"https://huggingface.co/{spec.repo}/resolve/{spec.revision}/{spec.remote}"
    routes: list[str] = [""]
    try:
        from app.proxy_config import download_proxy

        proxy = download_proxy()
        if proxy:
            routes.append(proxy)
    except Exception:  # noqa: BLE001 - нет настроек прокси — только напрямую
        pass
    last = ""
    for route in routes:
        try:
            _log.info("media_models: качаю %s (%s МБ)%s", spec.name, spec.size_mb, " через прокси" if route else "")
            _fetch(url, part, spec, route)
            part.replace(dest)
            return dest
        except MediaModelError:
            part.unlink(missing_ok=True)
            raise
        except (OSError, urllib.error.URLError, ValueError) as exc:
            part.unlink(missing_ok=True)
            # Текст ошибки прокси может нести адрес с паролем — в лог и в ответ только род ошибки.
            last = type(exc).__name__
            _log.warning("media_models: %s не скачалась (%s)%s", spec.name, last, " через прокси" if route else "")
    raise MediaModelError(missing_text(model_id) + f" (сеть: {last})")


def ensure(model_id: str) -> Path:
    """Путь к весам: найти, а если нет и модель качается — скачать (один раз)."""
    path = find(model_id)
    if path is not None:
        return path
    with _DOWNLOAD_LOCK:
        path = find(model_id)
        if path is not None:
            return path
        return download(model_id)


def status() -> list[dict]:
    out = []
    for spec in MODELS.values():
        path = find(spec.id)
        out.append({"id": spec.id, "name": spec.name, "licence": spec.licence, "present": path is not None,
                    "path": str(path) if path else None, "size_mb": spec.size_mb, "source": spec.source,
                    "auto_download": bool(spec.repo)})
    return out


def threads() -> int:
    try:
        value = int(os.environ.get(ENV_THREADS) or 0)
    except ValueError:
        value = 0
    if value > 0:
        return value
    return max(1, min(8, (os.cpu_count() or 4)))


def job_timeout() -> float:
    try:
        return max(30.0, float(os.environ.get(ENV_TIMEOUT) or DEFAULT_TIMEOUT_SEC))
    except ValueError:
        return DEFAULT_TIMEOUT_SEC


def providers(gpu_ok: bool = True) -> list[str]:
    """CUDA, если есть onnxruntime-gpu и не выключено ``MEDIA_MODELS_GPU=0``; иначе CPU (в контейнере GPU нет)."""
    import onnxruntime as ort

    wanted = gpu_ok and (os.environ.get(ENV_GPU) or "1").strip().lower() not in {"0", "false", "no", "off"}
    have = set(ort.get_available_providers())
    if wanted and "CUDAExecutionProvider" in have:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


class Deadline:
    """Потолок времени задачи: ``check()`` между кадрами — дальше ``MediaTimeout``."""

    def __init__(self, seconds: float | None = None, what: str = "задача"):
        self.seconds = float(seconds if seconds is not None else job_timeout())
        self.what = what
        self.started = time.monotonic()

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def check(self) -> None:
        if self.elapsed() > self.seconds:
            raise MediaTimeout(f"{self.what}: дольше {self.seconds / 60:.0f} мин — остановил (потолок {ENV_TIMEOUT})")


@contextlib.contextmanager
def session(model_id: str, label: str = "") -> Iterator[Any]:
    """Сессия ONNX на время одной задачи: очередь тяжёлых задач, одна модель за раз, выгрузка после."""
    import onnxruntime as ort

    from app.heavy_queue import heavy_slot

    spec = MODELS[model_id]
    path = ensure(model_id)
    with heavy_slot("media_model", label or spec.name, need_mb=spec.need_mb), _JOB_LOCK:
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads()
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        # Без арены и шаблона памяти: пик ниже на гигабайты (BiRefNet с ареной просил 4+ ГБ при занятой машине),
        # а скорость почти та же — тензоры большие, аллокаций мало.
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        sess = ort.InferenceSession(str(path), options, providers=providers(spec.gpu))
        try:
            yield sess
        finally:
            del sess
            gc.collect()
            try:
                from app import memory

                memory.release()
            except Exception:  # noqa: BLE001 - очистка — удобство
                pass


def describe_speed() -> dict:
    """Ориентиры скорости (замер 01.12 на ПК владельца: CPU 8 потоков onnxruntime под нагрузкой соседей; GPU —
    RTX 4070 Ti, onnxruntime CUDA) — для подсказок."""
    return {
        "rife_sec_per_drawn_frame": {"cpu": {"1280x720": 1.0, "1920x1080": 2.4},
                                     "gpu": {"1280x720": 0.02, "1920x1080": 0.05}},
        "birefnet_sec_per_frame": {"cpu": 1.2, "gpu": 0.06},
        "lama_sec_per_region": {"cpu": 2.2, "gpu": None},
    }
