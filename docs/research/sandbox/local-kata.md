# Проверка Sandbox на Apple Silicon

Стенд проверяет нижнюю часть выполнения программы — OCI, containerd, Kata, Cloud Hypervisor и гостевой процесс на Linux/arm64. Требуются macOS с поддержкой вложенной виртуализации, Lima с VZ, Go и Python проекта. Установка не обращается к облачному аккаунту, удалённому кластеру или Docker API. macOS и VZ относятся к машине разработчика. Для рабочего Linux-узла они не требуются.

## Комплект

Укажи в `KIT` абсолютный путь к каталогу импортированных файлов. Храни комплект вне Git. До импорта сверь контрольные суммы с источниками дистрибутивов. Стенд проверяет три SHA-256 из [скрипта](../../../scripts/testing/sandbox_kata.py) перед созданием VM.

| Файл | Содержимое |
|---|---|
| `ubuntu.img` | [Ubuntu 26.04 Server Cloud Image arm64](https://cloud-images.ubuntu.com/releases/26.04/release/) с SHA-256 `acb311a9343b123eab094ffd2bc21ba29dea96a39d40f24f0aff3feef1492a89`. Каталог релиза обновляется. Для повторных проверок используй сохранённый файл. |
| `kata-verified.tar.zst` | [Kata 4.4.0 arm64](https://github.com/kata-containers/kata-containers/releases/tag/4.4.0), включая Cloud Hypervisor, virtiofsd, гостевое ядро и образ. |
| `ctr.tar.gz` | [containerd 2.4.3 linux-arm64](https://github.com/containerd/containerd/releases/tag/v2.4.3). |
| `runtime.tar` | Экспорт платформенного окружения Linux/arm64 в формате OCI image layout 1.0.0 с одним манифестом и несжатыми слоями. Для проверки нужны PHP CLI, Composer Semver 3.4.4 с автозагрузчиком в `/src/vendor/autoload.php`, `mkdir` и `cp`. Переменная `RUNTIME_DIGEST` содержит проверенный `sha256:…` манифеста. |
| `task-arm64` | Статический бинарный файл из исходников гостевого процесса. |

Собери бинарный файл из корня проекта.

```sh
(cd apps/sandbox/guest/shim && CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -ldflags="-s -w" -o "$KIT/task-arm64" .)
```

## Происхождение компонентов

Для испытанного комплекта сохранены [SHA-256 установленных файлов](kata-arm64.sha256) и [заявленные лицензии пакетов PHP-окружения](php-arm64-packages.tsv). Список окружения прочитан из базы APK и метаданных Composer по порядку слоёв опубликованного образа. Он содержит 49 пакетов Alpine и один пакет Composer.

| Компонент стенда | Лицензия проекта |
|---|---|
| [containerd и ctr 2.4.3](https://github.com/containerd/containerd/blob/v2.4.3/LICENSE) | Apache-2.0 |
| [Kata Containers 4.4.0](https://github.com/kata-containers/kata-containers/blob/4.4.0/LICENSE) | Apache-2.0 |
| [Cloud Hypervisor 54.1](https://github.com/cloud-hypervisor/cloud-hypervisor/blob/main/CONTRIBUTING.md) | Apache-2.0 и BSD-3-Clause по файлам |
| [virtiofsd 1.14.0](https://gitlab.com/virtio-fs/virtiofsd/-/blob/v1.14.0/Cargo.toml) | Apache-2.0 AND BSD-3-Clause |
| [Ядро Linux](https://docs.kernel.org/process/license-rules.html) | GPL-2.0-only для ядра в целом |
| [Lima 2.3.1](https://github.com/lima-vm/lima/blob/v2.3.1/LICENSE) для локальной машины | Apache-2.0 |

В `$KIT/notices` сохранены тексты лицензий основных проектов, файл блокировки Composer, список 670 пакетов Ubuntu и архив доступных файлов copyright с узла. Эти сведения относятся к конкретному измерению. Для выпуска ещё требуется полный состав гостевой ОС Kata, статических зависимостей и исходных пакетов, а также проверка обязательств по распространению каждого образа.

```sh
(cd "$KIT" && shasum -a 256 -c SHA256SUMS && shasum -a 256 -c CONTENTS.sha256)
limactl shell --workdir /tmp linnex-sandbox sudo sha256sum -c - < docs/research/sandbox/kata-arm64.sha256
```

## Проверка

Политика [capacity.toml](../../../deploy/sandbox/capacity.toml) устанавливается в `/etc/linnex/capacity.toml`. На стенде Lima допускается одна активная VM и 16 ожидающих заданий. Блокировки в `/run/linnex/slots` общие для всех процессов и пространств компании. Сборка и исполнение занимают слот до завершения уборки. Ожидание входит в дедлайн. Клиент не может менять политику узла. При переполнении очереди возвращается ошибка. Для измерений учитывай `queue_ms` отдельно от `startup_ms`.

Команда `up` предназначена для создания новой локальной VM `linnex-sandbox` с четырьмя CPU, 4 GiB памяти, виртуальным диском 12 GiB и без каталогов хоста. Системный сервис и агент устанавливаются только внутри неё. При установке скрипт записывает профиль Cloud Hypervisor в `/etc/kata-containers/runtime-rs/configuration.toml` внутри Ubuntu и перезагружает её. Для вложенного KVM профиль ядра [включает обработку регистров GICv3](https://twistco.github.io/foldyard/nested-virt/). Команда `verify` работает на запущенной VM и сохраняет `published.tar` в каталоге комплекта.

```sh
uv run python -m scripts.testing.sandbox_kata --cache "$KIT" up
uv run python -m scripts.testing.sandbox_kata --cache "$KIT" verify --digest "$RUNTIME_DIGEST"
```

Ожидаются две строки JSON с одним digest, разными идентификаторами загрузки ядра, сохранённым состоянием и результатами `true` для 2.5.1 и `false` для 3.0.0. Сборка запускает PHP lint, в образ выполнения попадает только объявленный файл из проекта. Проверка отклоняет совпадение загрузки с ядром узла, наличие маршрута IPv4, исходного файла сборки или права записи в файл программы.

## Проверка всех языков

Для [матрицы](load.md) используй комплект с каталогом `environments`. На этом Mac он расположен в `.sandbox-cache/kata/arm64-4.4.0`. Файлы окружения находятся за пределами Git. Переноси комплект вместе с лицензиями, файлами окружений и [контрольными суммами](environments.sha256). Тесты запускаются после `make test-up` на действующем локальном узле.

```sh
KIT="$PWD/.sandbox-cache/kata/arm64-4.4.0"
(cd "$KIT" && shasum -a 256 -c ENVIRONMENTS.sha256)
LINNEX_KATA_KIT="$KIT" uv run pytest -q tests/sandbox/test_kata_publication.py
```

| Проект | Основа | Подготовка |
|---|---|---|
| [Python](programs/python/sandbox.toml) | CPython 3.12, Debian bookworm | Локальный Linux/arm64 rootfs. |
| [Go](programs/go/sandbox.toml) | Alpine 3.22 | Go 1.27.5 для Linux/arm64. В сборочном слое находятся `compile`, `link`, архивы зависимостей стандартной библиотеки и их `importcfg`. |
| [JavaScript](programs/javascript/sandbox.toml), [TypeScript](programs/typescript/sandbox.toml) | Node.js 22.23.5 | Один и тот же OCI-образ с поддержкой модулей с типами. |
| [C#](programs/csharp/sandbox.toml) | .NET Runtime 10.0.16 для Linux/arm64 | Сборочный слой содержит [драйвер Roslyn](toolchains/roslyn/Compiler.cs), переносимые библиотеки из SDK 10.0.401 и эталонные сборки .NET 10. |
| [PHP](php-semver/sandbox.toml) | PHP CLI и Composer Semver | Включён в базовый комплект проверки восстановления. |

В ходе подготовки доверенных базовых образов использовались локальные экспорты Docker Desktop, SDK .NET на Mac и проверенные дистрибутивы Go и .NET. Docker Desktop не нужен worker для выполнения публикации. Автоматическая поставка всех базовых образов с нуля и полная лицензионная ведомость для распространения пока не проверены.

## Протокол попытки

Агент узла подтверждает готовность сборки или программы. CLI и A2A получают один `ProgramInput`. Для A2A образ фиксирует `invoke.listen_port`, процесс читает `GUEST_LISTEN_PORT` и принимает один POST на `/invoke` через loopback. После ответа процесс завершается. Адрес гостя остаётся внутри VM.

Поток containerd передаёт строки `<attempt>:<seq>:<kind> <json>`. Назначение получает номер 0. Каждый `call` увеличивает номер на единицу, `reply` повторяет номер запроса, `result` получает следующий. Один вызов допускает до 128 обращений к инструментам. Лимит тела кадра составляет 1 МиБ, для результата сборки он равен 128 МиБ. Данные после результата или ненулевой код выхода завершают попытку ошибкой.

Гостевая программа пишет один JSON-документ `CapabilityInvocation` со знаком перевода строки в `LINNEX_CALL_FD`, сбрасывает буфер и читает одну строку `CapabilityCallResponse` из `LINNEX_REPLY_FD`. Для следующего вызова используется та же пара дескрипторов. Секрет подписи и контекст вызова находятся в Sandbox. Самостоятельный запуск через команду `run` не выдаёт прав на инструменты. [Проверка на VM](../../../tests/sandbox/test_kata_publication.py) выполняет два обращения и проверяет ограничения подписи.

### Проверка дескрипторов

В копии соответствующего проекта из таблицы выше замени только файл программы. Для запуска через `LimaWorker.invoke` передай пустые объекты в `args`, `state` и `metadata`. На стороне теста проверь один запрос `state.get_nested` с `kwargs.path`, равным `value`. Верни `CapabilityCallResponse` со статусом `ok` и случайной строкой в `result`. Строка должна совпасть с полем `result` в stdout программы. Примеры проверяют короткий ответ, который помещается в одну запись канала.

**Go** · `main.go`

```go
package main

import (
	"encoding/json"
	"os"
)

func main() {
	send := os.NewFile(3, "call")
	receive := os.NewFile(4, "reply")
	if err := json.NewEncoder(send).Encode(map[string]any{"name": "state.get_nested", "kwargs": map[string]string{"path": "value"}}); err != nil {
		panic(err)
	}
	var result json.RawMessage
	if err := json.NewDecoder(receive).Decode(&result); err != nil {
		panic(err)
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		panic(err)
	}
}
```

**JavaScript и TypeScript** · `main.mjs` или `main.mts`

```javascript
import {writeSync,readSync} from "node:fs"
const call = Number(process.env.LINNEX_CALL_FD)
const reply = Number(process.env.LINNEX_REPLY_FD)
const buf = Buffer.alloc(4096)
writeSync(call, '{"name":"state.get_nested","kwargs":{"path":"value"}}\n')
const size = readSync(reply, buf)
process.stdout.write(buf.subarray(0, size))
```

**PHP** · `main.php`

```php
<?php
$send=fopen("php://fd/3","w");
$reply=fopen("php://fd/4","r");
fwrite($send,'{"name":"state.get_nested","kwargs":{"path":"value"}}'."\n");
fflush($send);
echo fgets($reply);
```

**C#** · `Main.cs`

```csharp
using System;
using System.IO;
using Microsoft.Win32.SafeHandles;
using var send = new StreamWriter(new FileStream(new SafeFileHandle((IntPtr)3,false),FileAccess.Write));
using var reply = new StreamReader(new FileStream(new SafeFileHandle((IntPtr)4,false),FileAccess.Read));
send.WriteLine("""{"name":"state.get_nested","kwargs":{"path":"value"}}""");
send.Flush();
Console.WriteLine(reply.ReadLine());
```

## Запуск своего проекта на локальном узле

На этом Mac комплект уже лежит в `.sandbox-cache/kata/arm64-4.4.0`. Пример [php-semver](php-semver/sandbox.toml) проходит тот же путь, что любой другой каталог. Укажи чистую папку проекта с `sandbox.toml` в корне. В снимок попадают все файлы, включая скрытые. Подготовь каталог без секретов. Ссылки, специальные файлы, `.git`, `.env` и деревья больше 50 МиБ отклоняются.

```sh
KIT="$PWD/.sandbox-cache/kata/arm64-4.4.0"
PROGRAM_DIGEST=$(uv run python -m scripts.testing.sandbox_kata --cache "$KIT" publish \
    --environment "$KIT/environment.json" --project docs/research/sandbox/php-semver)
printf '%s\n' '{"args":{"version":"2.8.9"},"state":{"n":10},"metadata":{}}' | \
    uv run python -m scripts.testing.sandbox_kata --cache "$KIT" run --digest "$PROGRAM_DIGEST"
```

Публикация печатает digest в stdout. Метрики поступают в stderr. Повторные вызовы `run` требуют только установленного образа и входного документа. Каждый получает новую VM. Проект может использовать любой интерпретатор или бинарный файл, доступный в его Linux/arm64-окружении. Для сборки задай `build.steps` и `build.outputs`. Для проекта без сборки достаточно `invoke.kind = "cli"` и `invoke.argv`. Форматы входа — `stdin_json` и `argv_text`, результата — `json` и `text`.

Файл `environment.json` задаёт доверенный владелец стенда по [BuildEnvironment](../../../core/sandbox/build.py). Поле `shim_digest` закрепляет SHA-256 бинарника. Для `runtime` и `builder` нужны digest манифеста и список уже установленных пакетов. Отдельный builder с другим digest читается из `builder.tar`. Этот комплект использует один образ для обеих ролей. Для других комплектов сверяй значения с их источником.

```json
{
  "architecture": "arm64",
  "runtime": {"digest": "sha256:f12caa4f7354b3084c56ab39ff6d24027bd77f0d350b12578e6d835bd17d7c09", "packages": []},
  "builder": {"digest": "sha256:f12caa4f7354b3084c56ab39ff6d24027bd77f0d350b12578e6d835bd17d7c09", "packages": []},
  "shim_digest": "sha256:4ad1cde0ae92fa0757f53f1f01d34640b01ae0ba98c065d470f51f7eb6eda087"
}
```

Команды локального стенда работают в одном пространстве `local`. На этом пути проверены PHP с Composer и отдельный проект `sh` с `awk`. Для второго после публикации каталог переместили. Вызов по digest вернул `ALPHA BETA 42` для входа `alpha beta 42`.

## Восстановление без внешней сети

Создай независимую VM командой `up` в отдельном пустом `LIMA_HOME`. На этой тестовой машине отключи DNS и внешние маршруты, сохрани локальный канал управления. Передай на проверку только `published.tar` и digest из результата предыдущего запуска. `restore` требует пустой список namespace containerd и отсутствие маршрута по умолчанию для обеих версий IP. Содержимое архива проверяется заново в пустом хранилище.

```sh
uv run python -m scripts.testing.sandbox_kata --cache "$KIT" restore --digest "$PROGRAM_DIGEST"
```

Остановить тестовую VM в выбранном `LIMA_HOME` можно командой `limactl stop linnex-sandbox`.

## Результат 14 декабря 2026 года

[Протокол замеров](kata-arm64.json) содержит версии, SHA-256, загрузки ядер и все шесть результатов. Две чистые установки Ubuntu использовали containerd 2.4.3, Kata 4.4.0 и Cloud Hypervisor 54.1. Узел работал на Linux 7.0.0-44, каждая гостевая VM на Linux 6.18.62. Первый стенд опубликовал PHP с Composer Semver. Второй получил архив, восстановил программу при остановленном systemd-resolved и без внешних маршрутов, затем заново собрал проект из локального окружения. Во всех случаях совпал digest программы. Запрос отсутствующего digest завершился ошибкой. После вызовов не осталось задач и контейнеров.

| Сценарий | Старт VM до ready, мс | От назначения до результата, мс |
|---|---:|---:|
| Первая публикация | 12 609 / 11 908 | 1 008 / 1 024 |
| Восстановление | 13 032 / 12 047 | 1 039 / 974 |
| Повторная автономная сборка | 13 002 / 13 595 | 1 667 / 1 194 |

Начало измерения — непосредственно перед резервированием VM на узле. Метка ready поступает от гостевого процесса до передачи входных данных. Время завершения учитывается отдельно. Выборка из двух вызовов на сценарий показывает работоспособность и стоимость вложенной виртуализации. Для p95 и оценки плотности на Linux/amd64 нужен отдельный прогон. Критерии скорости из [плана](implementation.md#133-критерии-производительности) на этом стенде не достигнуты.

Контур проверки начинается с импортированного окружения. Доступ к публичным репозиториям при запуске ему не требуется. В эксперименте исходное окружение с PHP и Composer было подготовлено с использованием уже установленного Docker Desktop и локального кеша. Доставка `runtime.tar`, лицензии пакетов и восстановление всех окружений входят в отдельную приёмку. Подключение к версиям Flows и запуск из редактора здесь не проверяются.
