# Загрузка моделей на RTX A4000

Исследование от 22 декабря 2026 года к [аудиту GPU-сервиса](litserve-gpu-2026-12.md). Задача — вместить больше моделей на одной карте 16 ГБ при сохранении качества RAG и задержек речи.

**Первый эксперимент для плотности моделей — Qwen3-Embedding в GGUF Q8_0 на llama.cpp. Первый эксперимент для ускорения чтения локальных весов — штатный загрузчик без второй копии.** Если измерения покажут, что старт ограничивает диск, сравнить InstantTensor и Model Streamer. Сохранить Linnex AI Router единственной точкой вызова инференса, все движки разместить за локальным провайдером.

## В какой момент расходуется память

| Задача | Что измерить | Что может изменить результат |
|---|---|---|
| Скачивание в PVC | Время получения отсутствующей ревизии, байты на диске | Подготовленный локальный снимок, исключение лишних форматов |
| Загрузка с диска на GPU | Время открытия, чтения, преобразования типа и переноса, пиковые RAM и VRAM | mmap, прямое назначение весов, асинхронное чтение и перенос |
| Прогрев | Время до первого корректного ответа для этой ревизии | Инициализация CUDA, сборка движка, компиляция, размер входа |
| Одновременно прогретые модели | Суммарная VRAM в покое и на смешанной нагрузке | Квантизация, единственная копия каждой ревизии, активации, ограничение размера пакета |
| Смена моделей | p95 от решения о загрузке до первого ответа, доля промахов | Кэш RAM, снятие маршрута и выгрузка, приоритет речи |

Быстрый загрузчик позволяет чаще менять модели. При неизменном представлении весов он сам по себе не уменьшает их постоянный размер на GPU.

## Что обнаружено в реализации

- [Загрузчик каталога](../../apps/provider_litserve/model_ops.py) передаёт ревизию в `snapshot_download`, но отбрасывает возвращённый путь. Вызов не ограничивает набор скачиваемых файлов. [Каталог](../../apps/provider_litserve/catalog.py) для двух моделей RAG возвращает только HF ID. [Embedding](../../apps/provider_litserve/embedding/engines.py) и [rerank](../../apps/provider_litserve/reranker/engines.py) загружаются по ID и кэшируются по нему. Для двух ревизий одного репозитория это один ключ. Возможна загрузка другой версии при изменении ветки.
- У [TTS](../../apps/provider_litserve/tts/engines.py) ключ содержит ещё и API ID. Псевдонимы могут дублировать веса. При удалении модели `_purge_hf_cache` выбирает все ревизии данного репозитория. До разрешения совместного использования весов проверять ссылки активных и скачанных моделей на каждую ревизию.
- В FlagEmbedding 1.4.2 при наших флагах модель сначала создаётся в FP32, затем вызывается `.half()`. Это кандидат на экономию RAM и времени преобразования. В [GigaAM](../../apps/provider_litserve/stt/engines.py) модель создаётся на CPU, затем отдельно читается `pytorch_model.bin`, выполняются копирование и перенос на GPU. Здесь уже выявлена несовместимость инициализации через meta с FeatureExtractor. Начать с проверки формата архива и `mmap`, затем отдельно проверить `assign`, dtype, буферы и соответствие транскрипций.
- Для публикации маршрута зафиксировать в Postgres разрешённый commit, формат, точность и конфигурацию. Рабочий процесс открывает конкретный локальный снимок. Для каждой реплики подтверждать фактический проход по модели. Перед выгрузкой прекратить допуск на эту ревизию, дождаться завершения работы, измерить освобождение памяти. Статус скачивания хранить отдельно от доступности на GPU.

## Локальная проверка на CPU

[20 исходных замеров](litserve-loading-2026-12.csv) выполнены на macOS arm64, Torch 2.15.0, Safetensors 0.8.0. Один набор FP32 весов размером 512 МиБ, 32 линейных слоя 2048 × 2048 без смещения, два потока. Пять раундов со сменой порядка, отдельный процесс для каждого запуска. Время включает создание модели, загрузку и суммирование всех параметров, чтобы учесть отложенное чтение. Импорт библиотек исключён. Системный файловый кэш не очищался. Контрольные суммы совпали.

| Метод | Медиана прироста пика RSS, МиБ | Медиана общего времени, мс | Диапазон, мс |
|---|---:|---:|---:|
| PyTorch с копированием | 1 059 | 987 | 315–2 562 |
| PyTorch mmap с копированием | 1 045 | 3 683 | 1 220–5 347 |
| PyTorch mmap + meta + assign | 546 | 224 | 58–1 692 |
| Safetensors + meta + assign | 540 | 1 444 | 62–2 071 |

При отказе от второй копии прирост пика RSS уменьшился примерно на 48–49%. Большой разброс времени исключает уверенный вывод о быстрейшем формате. На Linux с CUDA требуется измерять также время переноса и первого ответа. Влияние на VRAM здесь не измерялось. Описание механизмов приведено в [рекомендациях PyTorch](https://docs.pytorch.org/tutorials/recipes/recipes/module_load_state_dict_tips.html) и [API Safetensors](https://huggingface.co/docs/safetensors/en/api/torch).

<details>
<summary>Воспроизведение теста на macOS</summary>

Сохранить как отдельный файл Python и запустить в окружении с указанными версиями. Требуется около 1 ГиБ временного диска. На Linux единица ru_maxrss — КиБ, для получения МиБ делить на 1024.

```python
import sys, subprocess, tempfile, time, resource, statistics, json, random
from pathlib import Path
import torch
from safetensors.torch import save_file,load_file
torch.set_num_threads(2)
def model(device):
    return torch.nn.Sequential(*(torch.nn.Linear(2048,2048,bias=False,device=device) for i in range(32)))
def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/2**20
def run(path,mode):
    startmem=rss()
    a=time.perf_counter()
    assign=mode in ('assign','safe')
    m=model('meta' if assign else 'cpu')
    b=time.perf_counter()
    if mode=='safe':
        sd=load_file(str(path/'m.safetensors'),device='cpu')
    else:
        sd=torch.load(path/'m.pt',map_location='cpu',weights_only=True,mmap=mode!='copy')
    m.load_state_dict(sd,assign=assign)
    c=time.perf_counter()
    check=sum(p.detach().sum(dtype=torch.float64).item() for p in m.parameters())
    d=time.perf_counter()
    print(json.dumps([round(1000*t,2) for t in [b-a,c-b,d-c,d-a]]+[round(rss()-startmem,2),check]))
if len(sys.argv)>1:
    run(Path(sys.argv[1]),sys.argv[2])
else:
    torch.manual_seed(19)
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)
        sd=model('cpu').state_dict()
        torch.save(sd,path/'m.pt')
        save_file(sd,str(path/'m.safetensors'))
        del sd
        records={k:[] for k in ['copy','mmap','assign','safe']}
        for i in range(5):
            for mode in random.Random(i).sample(list(records),4):
                rec=json.loads(subprocess.check_output([sys.executable,__file__,tmp,mode]))
                print(i,mode,rec,flush=True)
                records[mode].append(rec)
        assert len(set(row[-1] for group in records.values() for row in group))==1
        for mode,group in records.items():
            print('median',mode,list(map(statistics.median,zip(*group))))
```

</details>

## Выбор движков и загрузчиков

| Технология | Что даёт | Применимость |
|---|---|---|
| [Transformers](https://huggingface.co/docs/transformers/en/models) и Safetensors | Выбор точности при загрузке, параллельное чтение, отображение файла в память | База сравнения для текущих Qwen. Проверить лишние преобразования в обёртках |
| [InstantTensor](https://github.com/scitix/InstantTensor) | Перекрывает чтение и перенос на GPU, поддерживает несколько режимов I/O | Первым сравнить на локальном диске при частой смене весов. В [PyPI](https://pypi.org/project/instanttensor/0.2.2/) есть сборка для Linux x86-64 CPython 3.14. Авторский результат 1,77 с на Qwen3-30B-A3B получен на H200 |
| [NVIDIA Model Streamer](https://github.com/dsx-ai-factory/model-streamer) | Параллельное чтение в CPU-буферы с одновременной подачей тензоров на GPU | Особенно интересен для NFS и S3. [Замеры разработчиков](https://github.com/dsx-ai-factory/model-streamer/blob/master/docs/src/benchmarks.md) охватывают 61–641 ГиБ на B200, существенно крупнее нашего набора |
| [fastsafetensors](https://github.com/foundation-model-stack/fastsafetensors/blob/main/docs/overview.md) | GPUDirect Storage и запасной путь через буфер | Сначала проверить [поддержку хранилища](https://docs.nvidia.com/gpudirect-storage/release-notes/support-matrix.html). В [текущей ветке](https://github.com/foundation-model-stack/fastsafetensors/blob/main/pyproject.toml) требование Torch ≥2.13 для Python 3.14 относится только к дополнительному набору benchmark. Совместимость самого загрузчика с Torch 2.12 в поде требует проверки |
| [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) | GGUF, частичный перенос на GPU, выгрузка простаивающих моделей с резервом памяти | [Официальный Qwen3-Embedding-0.6B Q8_0](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/tree/main) занимает 639 МБ против [1,19 ГБ](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/tree/main) у исходного файла. Для [реранкера](https://github.com/ggml-org/llama.cpp/blob/master/conversion/qwen.py) проверить собственную конвертацию и совпадение баллов. Механизм выгрузки не гарантирует жёсткий предел VRAM |
| [TensorRT](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/capabilities.html) и [ONNX Runtime CUDA](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider) | TensorRT позволяет подгружать часть весов из RAM во время работы. ORT позволяет ограничить собственный пул | Измерить задержку на GigaAM и RAG. У ORT лимит пула не ограничивает всю память процесса. Перенос весов при каждом проходе может ухудшить задержку |
| [vLLM-Omni](https://docs.vllm.ai/projects/vllm-omni/en/latest/features/sleep_mode/) и [TensorRT Edge-LLM](https://github.com/NVIDIA/TensorRT-Edge-LLM/blob/main/docs/source/user_guide/examples/tts.md) | У первого есть режим сна стадий, у второго есть пример экспорта Qwen3-TTS 1.7B CustomVoice | Проверить отдельно на TTS. [A4000 относится к SM86](https://developer.nvidia.com/cuda/gpus). В [матрице Edge-LLM](https://github.com/NVIDIA/TensorRT-Edge-LLM/blob/main/docs/source/user_guide/getting_started/support-matrix.md) есть сборка SM86, но x86-64 имеет статус Developer. Для Talker указан FP16 |
| [NVIDIA Dynamo Model Express и GPU Memory Service](https://docs.nvidia.com/dynamo/latest/knowledge-base/modular-components/model-express) | Реплики могут переиспользовать уже загруженные веса. GMS сохраняет их при перезапуске движка на той же GPU | Отложить до появления нескольких реплик одной модели. GMS имеет экспериментальный Kubernetes API |

## Порядок эксперимента на A4000

1. Сначала устранить пик реранкера, описанный в [первом отчёте](litserve-gpu-2026-12.md). Зафиксировать версии и базовую линию на всех прогретых моделях. Подмешать индексацию к одновременным ASR, TTS и поиску.
2. Подменять по одной модели. Сначала GGUF Q8_0 эмбеддер, затем реранкер. Сопоставить VRAM и задержки всего набора, включая дополнительные процессы. Проверить инструкцию, pooling, нормализацию и Recall@k на существующем индексе. Для реранкера сопоставить оценки с эталонным шаблоном и nDCG@10.
3. Если важна частая смена весов, сравнить обычное чтение, InstantTensor и Model Streamer на том же PVC. Разделить холодный диск, тёплый файловый кэш и возврат из RAM. Проверять путь от запроса Router до первого корректного ответа. Не очищать системный кэш на рабочей ноде.
4. Победитель по плотности — максимальное число реально используемых прогретых ревизий, выдерживающих одинаковую нагрузку без OOM, выгрузок и нарушения требований к задержкам и качеству. Для редких моделей считать отдельно p95 времени переключения.
