# Вложенные модели ASR

Здесь находятся офлайн-модели **Systran faster-whisper** в формате CTranslate2
и русская **GigaAM v2 CTC** в формате ONNX. Whisper-модели мультиязычные;
GigaAM предназначена для русского аудио.

| Модель | Размер веса | Применение |
|---|---:|---|
| base | 145,217,532 байт (138.5 MiB) | быстрый черновик |
| small | 483,546,902 байта (461.2 MiB) | рекомендуемый баланс качества/скорости |
| medium | 1,527,906,378 байт (1,456.8 MiB) | более тяжёлая повторная проверка |

## GigaAM v2

Вложен квантованный CTC-вариант `v2_ctc.int8.onnx` размером 236,457,697 байт
(примерно 225.5 MiB). Файлы модели находятся в `gigaam-v2-onnx/`; SHA-256 и
размеры перечислены в `ASR_MODELS.csv`. Источник — ONNX-конверсия GigaAM v2,
ревизия `272ca4b`, MIT: [карточка модели](https://huggingface.co/istupakov/gigaam-v2-onnx),
[исходный репозиторий GigaAM](https://github.com/salute-developers/GigaAM).
RNN-T-вариант в комплект не входит.

Для транскрибации нужен вложенный `onnx-asr` runtime 0.12.0:

```powershell
Инструменты\run_gigaam_asr.cmd --input Исходники\Донор_локализации\audio.wav
```

Скрипт использует только локальную модель в offline-режиме; результат сохраняет
в `Анализ/Аудио/файлы/` как JSON-кандидат для проверки.

Запуск из корня проекта:

```powershell
Инструменты\run_asr.cmd --input Исходники\Донор_локализации\audio.wav --model small --language ru
```

Допустимые `--model`: `base`, `small`, `medium`; `--language`: `ru`, `en`, `auto`.
Результат по умолчанию попадает в `Анализ/Аудио/файлы/` и помечен как кандидат,
требующий проверки прослушиванием. Скрипт использует только локальные веса и не
скачивает модели из сети.

Для директории с уже декодированными WAV есть пакетный режим с одной загрузкой
модели, SHA-256 и таймкодами сегментов:

```powershell
Инструменты\run_asr_batch.cmd --input-dir Анализ\Аудио\файлы\wav --recursive --model small --language auto --resume
```

Он создаёт CSV с одной строкой на WAV. `--resume` пропускает файл только если
его путь, SHA-256, модель, язык и параметры распознавания совпадают с
успешной предыдущей транскрибацией.

SHA-256 и размеры всех файлов моделей — в `ASR_MODELS.csv`. Официальные карточки
моделей и лицензия: [base](https://huggingface.co/Systran/faster-whisper-base),
[small](https://huggingface.co/Systran/faster-whisper-small),
[medium](https://huggingface.co/Systran/faster-whisper-medium). В карточках указана
MIT; текст лицензии приложен здесь. Python runtime и faster-whisper находятся в
`../external/asr_runtime/`.
