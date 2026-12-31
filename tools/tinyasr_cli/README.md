# tinyasr-cli

Обёртка над библиотекой [tinyasr](https://github.com/dkaraush/tinyasr) для `app/tiny_asr.py`: звук 16 кГц моно → JSON
со словами. Расшифровка русских исходников и голосовые команды; субтитры, цензура и проверки остаются на Whisper.

```
tinyasr-cli --model en-ru-uk.tzf --vad silero_vad.onnx [--lang ru] [--threads 4] [--beam 4] [--hint ФРАЗА]... ЗВУК.wav
```

`ЗВУК` — wav (PCM s16le, 1 канал, 16000 Гц) или `-`: сырой s16le со stdin. `--hint` можно повторять: имена и термины,
к которым склонять распознавание. Ответ — строка JSON в stdout; ошибка — текст в stderr и код 1 (2 — аргументы).

## Откуда и лицензии

- Библиотека: коммит `c2e03f26442ab2e4b9e14c3919a85eede2f86d84` (29.12.2026), Apache-2.0, зависимостей нет.
- Модель `en-ru-uk.tzf` — из того же репозитория (`models/en-ru-uk.tzf.gz`, распакована), Apache-2.0,
  sha256 `78ab8bfdf294829dcc804ec9403283bb9ce4e69483ea59812c49ea5934b7ee69`.
- `silero_vad.onnx` — Silero VAD, MIT, sha256 `f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31`.

Код библиотеки прочитан на сеть, файлы и процессы: сети и запуска программ нет, открываются только переданные файлы.
Ещё он читает переменные `TINYASR_*`, `INT8_DOT`, `MAX_SYMBOLS` (сервис запускает программу с пустым окружением).

## Сборка (Windows → статичный Linux-бинарник)

Исходники — в папке `upstream` рядом (в git не лежит; репозиторий библиотеки весит 2 ГБ, целиком не клонировать).
На ПК владельца они в `D:\vvf-offload\tinyasr\upstream`:

```powershell
cmd /c mklink /J upstream D:\vvf-offload\tinyasr\upstream
rustup target add x86_64-unknown-linux-musl
$env:CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER = "rust-lld"
cargo build --release --target x86_64-unknown-linux-musl
cmd /c rmdir upstream      # снять junction до удаления worktree, иначе снесёт исходники
```

Тесты — `cargo test` (нужен компоновщик MSVC). Готовый файл — в `D:\vvf-offload\tinyasr\deploy\opt\tinyasr\` вместе с
моделями и лицензиями; как он попадает в образ — `docs/deploy.md`, раздел «TinyASR».
