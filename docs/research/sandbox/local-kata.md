# Проверка Sandbox на Apple Silicon

Стенд проверяет Flows, HTTP-контракт Sandbox, OCI, containerd, Kata, Cloud Hypervisor и гостевой процесс на Linux/arm64. Требуются macOS с поддержкой вложенной виртуализации, Lima с VZ, Rust и Python проекта. Установка не обращается к облачному аккаунту, удалённому кластеру или Docker API. macOS и VZ относятся к машине разработчика. Для рабочего Linux-узла они не требуются.

## Подготовка функций

Rust проверяет исходники при публикации через `syntax::prepare`. Грамматики пяти языков входят в бинарник Sandbox. Для исполнения нужен идентификатор опубликованной программы.

```sh
KIT="${LINNEX_KATA_KIT:-$PWD/.sandbox-cache/rust-kit}"
SDK_MANIFEST="$PWD/docs/research/sandbox/sdk-arm64.sha256"
(cd "$KIT" && shasum -a 256 -c "$SDK_MANIFEST")
LINNEX_KATA_KIT="$KIT" make test-up WORKERS=1 WAIT_FOR_STACK=1
LINNEX_KATA_KIT="$KIT" uv run pytest -n1 -q tests/sandbox/test_sdk_project.py tests/sandbox/test_kata_publication.py
```

Для примеров с пакетами и инструментами нужны Wiki, RAG и доступ к реестрам при публикации. Запусти `uv run pytest -n0 -m network --reruns 0 tests/sandbox/test_kata_publication.py tests/flows/e2e/test_code_agent_e2e.py::test_code_agent_project_tool`.

## Профиль узла

Сверь [контрольные суммы](kata-arm64.sha256) через `limactl shell --workdir /tmp linnex-sandbox sudo sha256sum -c - < docs/research/sandbox/kata-arm64.sha256`. В госте Kata PID 1 — `/usr/bin/kata-agent`. Отключено подключение интерфейсов, отдельный namespace и seccomp обязательны. A2A использует loopback. При замере запиши очередь отдельно от ожидания ready и от проверки завершения процесса. Для серии с конкуренцией сравни время ожидания у каждого клиента и проверь уникальность boot ID.

## Комплект

Укажи в `KIT` абсолютный путь к каталогу импортированных файлов. Храни комплект вне Git. До импорта сверь контрольные суммы с источниками дистрибутивов. Стенд проверяет три SHA-256 из [скрипта](../../../scripts/testing/sandbox_kata.py) перед созданием VM.

| Файл | Содержимое |
|---|---|
| `ubuntu.img` | [Ubuntu 26.04 Server Cloud Image arm64](https://cloud-images.ubuntu.com/releases/26.04/release/) с SHA-256 `acb311a9343b123eab094ffd2bc21ba29dea96a39d40f24f0aff3feef1492a89`. Каталог релиза обновляется. Для повторных проверок используй сохранённый файл. |
| `kata-verified.tar.zst` | [Kata 4.4.0 arm64](https://github.com/kata-containers/kata-containers/releases/tag/4.4.0), включая Cloud Hypervisor, virtiofsd, гостевое ядро и образ. |
| `ctr.tar.gz` | [containerd 2.4.3 linux-arm64](https://github.com/containerd/containerd/releases/tag/v2.4.3). |
| `runtime.tar` | Экспорт платформенного окружения Linux/arm64 в формате OCI image layout 1.0.0 с одним манифестом и несжатыми слоями. Для проверки нужны PHP CLI, Composer Semver 3.4.4 с автозагрузчиком в `/src/vendor/autoload.php`, `mkdir` и `cp`. Переменная `RUNTIME_DIGEST` содержит проверенный `sha256:…` манифеста. |
| `task-arm64` | Статический бинарный файл из исходников гостевого процесса. |

Собери статический [гостевой процесс](../../../apps/sandbox/guest/src/main.rs) для Linux ARM64 и AMD64. У выбранного Rust toolchain должны быть установлены цели `aarch64-unknown-linux-musl` и `x86_64-unknown-linux-musl`, rustfmt и Clippy. Для сборки gRPC-клиента нужен `protoc` с базовыми определениями Google Protobuf. Зависимости поставляются по `apps/sandbox/Cargo.lock`. Для автономной сборки подготовь кеш Cargo и установи `CARGO_NET_OFFLINE=true`. Каталог `BASE` содержит проверенные окружения, `KIT` — отдельный каталог новой поставки. Команда не перезаписывает установленный каталог.

```sh
make lint-sandbox test-sandbox-rust sandbox-build
TARGET="${CARGO_TARGET_DIR:-$PWD/apps/sandbox/target}"
mkdir -p "$KIT"
cp "$TARGET/aarch64-unknown-linux-musl/release/sandbox-controller" "$KIT/"
for catalog in sdk environments; do
  "$TARGET/release/sandbox" release "$BASE/$catalog" "$TARGET" "$KIT/$catalog"
done
cp "$KIT/sdk/php-semver/task-arm64" "$KIT/sdk/php-semver/environment.json" "$KIT/"
cp "$BASE/runtime.tar" "$BASE/runtime.digest" "$BASE/ubuntu.img" "$BASE/kata-verified.tar.zst" "$BASE/ctr.tar.gz" "$KIT/"
cp -R "$BASE/notices" "$KIT/"
export LINNEX_KATA_KIT="$KIT"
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
DOCS="$PWD/docs/research/sandbox"
(cd "$KIT" && shasum -a 256 -c "$DOCS/sdk-arm64.sha256" -c "$DOCS/environments.sha256")
limactl shell --workdir /tmp linnex-sandbox sudo sha256sum -c - < docs/research/sandbox/kata-arm64.sha256
```

## Проверка хранилища

Выполни `"$TARGET/release/sandbox" audit "$KIT/programs" arm64` для непустого хранилища. Команда читает закреплённые манифесты и проверяет размеры, digest, конфигурацию, архитектуру и порядок слоёв OCI. Сумма байтов учитывает каждый объект один раз внутри компании.

Для сверки с PostgreSQL выгрузи из согласованного снимка `platform_shared` по одному объекту JSON на строку. Храни файл вне Git рядом с соответствующей копией хранилища.

```sql
SELECT row_to_json(s)
FROM (
    SELECT company_id, program_id, build_key, architecture, manifest_digest, image_bytes,
           source_digest, is_function, runtime_digest, builder_digest, shim_digest
    FROM sandbox_programs
    ORDER BY program_id
) AS s;
```

Передай файл четвёртым аргументом команды `"$TARGET/release/sandbox" audit "$KIT/programs" arm64 "$KIT/registry.jsonl"`. Для каждой строки проверяются идентификатор программы, уникальность, архитектура, наличие публикации в хранилище компании и суммарный размер её объектов. Аудит читает задание из последнего слоя, сверяет гостевой бинарник и пересчитывает ключ сборки. Для проверки digest исходников требуется сам снимок проекта. Дополнительные манифесты могут принадлежать сборщикам и окружениям. Команда ничего не удаляет. Ссылки из Flows и история версий требуют отдельной проверки.

## Проверка

Политика [capacity.toml](../../../deploy/sandbox/capacity.toml) устанавливается в `/etc/linnex/capacity.toml`. На стенде Lima лимиты задаёт установленный файл `/etc/linnex/capacity.toml`. Блокировки в `/run/linnex/slots` общие для всех процессов и пространств компании. Сборка и исполнение занимают слот до завершения уборки. Ожидание входит в дедлайн. Клиент не может менять политику узла. При переполнении очереди возвращается ошибка. Для измерений учитывай `queue_ms` отдельно от `startup_ms`.

Команда `up` предназначена для создания новой локальной VM `linnex-sandbox` с четырьмя CPU, 4 GiB памяти, виртуальным диском 28 GiB и без каталогов хоста. Системный сервис и агент устанавливаются только внутри неё. При установке скрипт записывает профиль Cloud Hypervisor в `/etc/kata-containers/runtime-rs/configuration.toml` внутри Ubuntu и перезагружает её. Для вложенного KVM профиль ядра [включает обработку регистров GICv3](https://twistco.github.io/foldyard/nested-virt/). Команда `verify` работает на запущенной VM и сохраняет `published.tar` в каталоге комплекта.

```sh
uv run python -m scripts.testing.sandbox_kata --cache "$KIT" up
LINNEX_KATA_KIT="$KIT" make test-up WAIT_FOR_STACK=1
LINNEX_KATA_KIT="$KIT" uv run pytest -n0 tests/sandbox/test_kata_publication.py::test_publication_and_isolation
```

Проверка публикует один проект дважды и выполняет три вызова по одному `program_id`. У каждой VM свой идентификатор загрузки, корень доступен только для чтения и нет сетевых маршрутов. Тест сверяет ответы, состояние и журнал.

## Локальные окружения SDK

Для сборки SDK подготовь отдельный пустой каталог `BUILD`. Нужен локальный .NET SDK 10 с эталонными сборками. [Загрузчик C#](../../../apps/sandbox/sdk/launcher.csproj) собирается без внешнего источника пакетов. В слой SDK входят только `launcher.dll` и `launcher.runtimeconfig.json`. На узле исполнения достаточно .NET Runtime. Пользовательский код компилирует Roslyn внутри сборочной VM.

Исходные окружения в `$KIT/environments` уже содержат проверенный гостевой процесс. Для проверки готовой поставки пропусти сборку библиотек. Перед установкой проверь базовые образы по манифесту репозитория. Используй Linux/arm64-пакеты для Python 3.12 и модули Node из lock-файла SDK. Команды выполняются из корня репозитория для нового комплекта.

```sh
MANIFEST="$PWD/docs/research/sandbox/environments.sha256"
(cd "$KIT" && shasum -a 256 -c "$MANIFEST")
make runtime-bootstrap
uv pip install --python-version 3.12 --python-platform aarch64-manylinux_2_36 \
    --only-binary :all: --target "$BUILD/packages/python" -r apps/sandbox/sdk/requirements.txt
uv run python -m scripts.dev.sandbox_sdk --kit "$KIT" --python "$BUILD/packages/python" \
    --node-modules .sandbox-cache/sandbox-node-modules/node_modules --destination "$BUILD/sdk"
```

Для выпуска укажи полученный каталог как `$BASE/sdk` и проверь [контрольные суммы SDK](sdk-arm64.sha256). Изменение библиотек меняет digest окружения. Для проверок укажи полный каталог выпуска в `LINNEX_KATA_KIT`.

```sh
make test-up WORKERS=1 WAIT_FOR_STACK=1
uv run pytest -n1 tests/flows/integration/test_code_agent_execution.py tests/flows/test_code_starter_templates.py
uv run python -m scripts.testing.sandbox_load --count 10 --clients 1 4
```

Пакеты загружаются при подготовке окружений. Для автономного переноса используй собранные образы и манифесты. В опубликованной программе сохранены все слои OCI. Передача `program_id` не требует повторной установки пакетов. В локальных запусках `make app` и `make test-up` общий узел и раздельные каталоги программ.

## Проверка всех языков

Для [матрицы](load.md) используй комплект с каталогом `environments`. По умолчанию стенд читает комплект из `.sandbox-cache/rust-kit`. Файлы окружения находятся за пределами Git. Переноси комплект вместе с лицензиями, файлами окружений и [контрольными суммами](environments.sha256). Тесты запускаются после `make test-up` на действующем локальном узле.

```sh
MANIFEST="$PWD/docs/research/sandbox/environments.sha256"
(cd "$KIT" && shasum -a 256 -c "$MANIFEST")
LINNEX_KATA_KIT="$KIT" uv run pytest -q tests/sandbox/test_kata_publication.py
```

Тесты используют PostgreSQL тестового стека и реальный Linux-узел. Для конкурентной публикации три запроса передают один снимок. В артефакт записывается идентификатор загрузки сборочной VM. Повторная сборка дала бы другой digest. Сценарий A2A проверяет смену компании между готовностью и назначением, освобождение без ввода и запуск в новой VM. После остановки проверяются задачи и контейнеры в пространстве компании.

| Проект | Основа | Подготовка |
|---|---|---|
| [Python](programs/python/sandbox.toml) | CPython 3.12, Debian bookworm | Локальный Linux/arm64 rootfs. |
| [Go](programs/go/sandbox.toml) | Alpine 3.22 | Go 1.27.5 для Linux/arm64. В сборочном слое находятся `compile`, `link`, архивы зависимостей стандартной библиотеки и их `importcfg`. |
| [JavaScript](programs/javascript/sandbox.toml), [TypeScript](programs/typescript/sandbox.toml) | Node.js 22.23.5 | Один и тот же OCI-образ с поддержкой модулей с типами. |
| [C#](programs/csharp/sandbox.toml) | .NET Runtime 10.0.16 для Linux/arm64 | Сборочный слой содержит [драйвер Roslyn](toolchains/roslyn/Compiler.cs), переносимые библиотеки из SDK 10.0.401 и эталонные сборки .NET 10. |
| [PHP](php-semver/sandbox.toml) | PHP CLI и Composer Semver | Включён в базовый комплект проверки восстановления. |

В ходе подготовки доверенных базовых образов использовались локальные экспорты Docker Desktop, SDK .NET на Mac и проверенные дистрибутивы Go и .NET. Docker Desktop не нужен worker для выполнения публикации. Автоматическая поставка всех базовых образов с нуля и полная лицензионная ведомость для распространения пока не проверены.

### Проверка пакетов

В проверке доставки 13 файлов из девяти источников SHA-256 внутри Kata совпали с выводом `sandbox lock`. Проверка `test_registry_artifacts_in_guest` читает в опубликованном образе образцы из Cargo, GitHub Codeload, Go Modules Proxy, Maven Central, npm и NuGet. Она подтверждает доставку байтов. Импорт и исполнение библиотек проверяют проекты Python, Node.js, Rust, Go, Java, .NET, PHP, Ruby и Lua.

### Установка библиотек в сборочной VM

`test_locked_project` публикует новый снимок для каждого проекта. Повторная публикация возвращает тот же ID. Два запуска должны обработать разные входы. [Node.js](../../../sdk/sandbox/examples/node_links) устанавливает `linkify-it` вместе с `uc.micro` и обращается к Wiki. [Rust](../../../sdk/sandbox/examples/rust_unicode) собирает программу нормализации Unicode через Cargo в автономном режиме. [Go](../../../sdk/sandbox/examples/go_wrap) собирает библиотеку переноса строк из архива модуля. [Java](../../../sdk/sandbox/examples/java_report) использует Gson из Maven Central. [PHP](../../../sdk/sandbox/examples/php_version) проверяет версии через установленный Composer Semver. [.NET](../../../sdk/sandbox/examples/dotnet_plural) загружает DLL пакета Humanizer.Core из NuGet. В `test_code_agent_project_tool[ruby]` Bundler устанавливает [зависимости отчёта](../../../sdk/sandbox/examples/ruby_report) из локального кэша RubyGems.

[Манифест Cheetah](../../../sdk/sandbox/examples/cheetah/sandbox.toml) выбирает из `uv.lock` два корневых пакета. Сборочная VM устанавливает проверенные архивы в `vendor/`. Временная копия содержит только входы задания. Содержимое базового SDK остаётся в слое образа.

На ARM64 [тест публикации](../../../tests/sandbox/test_kata_publication.py) проверил установку `jsonpatch` с `jsonpointer`, повторную публикацию и два вызова без архивов. [Тест Cheetah](../../../tests/flows/e2e/test_code_agent_cheetah_e2e.py) прошёл через Git, Documents, публикацию ноды, TaskIQ и FlowUI. В запросах к MockLLM проверены фрагменты двух статей Wikipedia.

Первый запрос сборки занял 53,2 с, повторный — 3,8 с. При одновременной сборке второго проекта первый запуск агента превысил 120 с. При отдельном повторе задача Flows завершилась за 53 с. Эти измерения включают внешние запросы и работу сервисов. Для задержки старта используй [методику замеров](hot.md).

### Инструмент на языке без встроенного SDK

В [проекте Lua](../../../sdk/sandbox/examples/lua_tool) среда `generic` предоставляет Alpine Linux. Сборочная машина получает пять архивов, включая интерпретатор, компилятор и нативный модуль JSON. В её рабочем каталоге `assemble.sh` исполняется по праву из `build.executables`. В итоговый образ входят файлы из `app/`. Команды для подготовки проекта приведены в [руководстве](../../../sdk/sandbox/README.md).

На локальном ARM64 две конкурентные публикации разных снимков с одинаковыми пакетами прошли проверку повторной публикации. Четыре вызова по сохранённым идентификаторам вернули ожидаемое число слов. Wiki зарегистрировал четыре успешных обращения к `/pages/markdown/parse`. Число загрузок из реестра в этом прогоне не измерялось. Для AMD64 проверены размеры и SHA-256 скачанных пакетов.

В тесте вложенного инструмента Flows получает исходники через Documents, сохраняет `program_id` внутри ноды и вызывает программу по запросу MockLLM. Во втором запросе к модели тест сверяет HTML для Ruby или число слов для Lua, а также число замечаний Wiki. Для каждого варианта в журнале должен быть ровно один `guest.invoke.completed`.

## Протокол попытки

Агент узла подтверждает готовность сборки или программы. Гость принимает один кадр `invoke` с данными вызова. Для A2A образ фиксирует `invoke.listen_port`, процесс читает `GUEST_LISTEN_PORT` и принимает один POST на `/invoke` через loopback. После ответа процесс завершается. Адрес гостя остаётся внутри VM.

Поток containerd передаёт строки `<attempt>:<seq>:<kind> <json>`. Назначение получает номер 0. Каждый `call` увеличивает номер на единицу, `reply` повторяет номер запроса, `result` получает следующий. Один вызов допускает до 128 обращений к инструментам. Лимит тела кадра составляет 1 МиБ, для результата сборки он равен 128 МиБ. Данные после результата или ненулевой код выхода завершают попытку ошибкой.

Гостевая программа пишет один JSON-документ `CapabilityInvocation` со знаком перевода строки в `LINNEX_CALL_FD`, сбрасывает буфер и читает одну строку `CapabilityCallResponse` из `LINNEX_REPLY_FD`. Для следующего вызова используется та же пара дескрипторов. Секрет подписи и контекст вызова находятся в Sandbox. Самостоятельный запуск через команду `run` не выдаёт прав на инструменты. [Проверка на VM](../../../tests/sandbox/test_kata_publication.py) выполняет два обращения и проверяет ограничения подписи.

### Проверка дескрипторов

В копии соответствующего проекта из таблицы выше замени только файл программы. Открой `async with worker.reserve(digest, build=False, timeout=60) as attempt` для `LimaWorker`. После готовности VM вызови `await attempt.assign(payload, call=call)` один раз. Передай в `payload` JSON в UTF-8 с пустыми объектами в `args`, `state` и `metadata`. На стороне теста проверь один запрос `state.get_nested` с `kwargs.path`, равным `value`. Верни `CapabilityCallResponse` со статусом `ok` и случайной строкой в `result`. Строка должна совпасть с полем `result` в stdout программы. Примеры проверяют короткий ответ, который помещается в одну запись канала.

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

## Локальный кэш образов

При обновлении контроллера на работающем узле проверь SHA-256 бинарника в комплекте по [манифесту](kata-arm64.sha256). Команда ждёт освобождения тестового стека, проверяет соединение с containerd до замены файла и перезапускает службу только при изменении запущенного бинарника.

```sh
uv run python -m scripts.testing.sandbox_kata --cache "$KIT" update-controller
limactl shell linnex-sandbox -- df -h /var/lib/linnex/containerd
```

При установке отсутствующего образа контроллер проверяет свободное место до получения слоёв. Если доступно менее 3 ГиБ, он удаляет до 32 ссылок за проход, пока не станет доступно 5 ГиБ или не закончатся кандидаты. Резерв учитывает скачивание и распаковку образа до 1 ГиБ. Контроллер проверяет фактическое свободное место после каждой группы. Общие слои могут оставаться заняты другими программами. При остатке менее 3 ГиБ после очистки установка завершается ошибкой.

Порядок очистки учитывает время обращения за время работы процесса. Для образов, к которым после запуска контроллера ещё не обращались, используется время создания записи в containerd. Занятые и прогреваемые VM держат образ до конца очистки окружения. Контроллер может освободить локальные копии разных компаний. У каждой записи проверяются пространство компании, имя и digest. Каталоги публикаций остаются в хранилище Sandbox.

На заполненном тестовом узле проверь свободное место до и после публикации нового снимка, затем запусти по сохранённому `program_id` программу, чья локальная копия была удалена. Проверь результат и отсутствие новой сборки. Команда `df` измеряет диск узла. Квоту компании проверяй отдельно по публикациям в хранилище Sandbox.

### Проверка кэша и запусков 20 декабря 2026 года

На локальном узле ARM64 с двумя слотами после установки нового снимка свободное место выросло с 285 МиБ до 5,8 ГиБ. Из 1 176 записей образов по digest исчезли 320. Для 233 из них в тестовом каталоге публикаций нашлись манифесты. SHA-256 каждого совпал с digest. Проверку повторного запуска по ID после удаления копии выполняет [test_concurrent_publish_uses_one_builder](../../../tests/sandbox/test_kata_publication.py).

В таблице время от запроса VM до результата в миллисекундах. [Измеритель](../../../apps/sandbox/examples/probe.rs) проверял результат `x + 1` и изменение состояния. В каждом режиме выполнено два запуска. Программа опубликована до замера. Для горячего запуска подготовка одноразовой VM завершилась заранее. Время Flows, HTTP и биллинга в измерение не входит.

| SDK | Холодная VM | Готовая VM | Из них назначение готовой VM |
| --- | ---: | ---: | ---: |
| Python | 5 443,67 / 5 642,22 | 66,51 / 66,47 | 0,90 / 0,59 |
| JavaScript | 5 278,72 / 5 143,43 | 48,71 / 47,15 | 0,99 / 0,70 |
| TypeScript | 6 482,88 / 6 354,04 | 57,75 / 47,17 | 1,00 / 0,71 |
| Go | 2 816,99 / 2 995,55 | 208,44 / 209,27 | 0,78 / 0,98 |
| C# | 7 282,88 / 7 358,04 | 628,14 / 609,33 | 0,82 / 0,72 |

До 50 мс завершились 3 из 10 горячих вызовов. Наибольшая часть времени после назначения приходится на передачу данных и выполнение внутри гостя. Go запускает скомпилированный процесс после назначения. [Загрузчик C#](../../../apps/sandbox/sdk/launcher.cs) прогревает CLR заранее и загружает пользовательскую сборку после получения входа. Для оценки стабильности и скорости пополнения пула нужна [нагрузочная серия](load.md).

## Публикация проекта на локальном узле

Добавь в `code_agent` каталог с [манифестом](../../../sdk/sandbox/README.md). Выбери среду, опубликуй и запусти ноду. Flows передаёт снимок при публикации и сохраняет `program_id`. В следующих вызовах исходники и архивы зависимостей не передаются.

Для воспроизводимой проверки используй один запуск стека и pytest. Стек удерживает блокировку до завершения тестов. Нужны доступ к реестрам на этапе сборки и сетевой доступ к GitHub и Wikipedia для Cheetah.

```sh
LINNEX_KATA_KIT="$KIT" uv run python -m scripts.testing.stack up --infra --wait-for-stack --pytest-after \
    -n0 -m 'network or not network' --reruns 0 \
    tests/files/test_chunked_upload_api.py tests/files/test_docs_placement_paths.py \
    tests/sandbox/test_kata_publication.py::test_registry_artifacts_in_guest \
    tests/sandbox/test_kata_publication.py::test_locked_project \
    tests/flows/e2e/test_code_agent_e2e.py::test_code_agent_project_tool \
    tests/flows/e2e/test_code_agent_cheetah_e2e.py::test_code_agent_cheetah_flow_ui_chat
```

Остановить тестовую VM в выбранном `LIMA_HOME` можно командой `limactl stop linnex-sandbox` после завершения всех проверок на узле.

## Инструменты на Kata, 20 декабря 2026 года

На Linux/arm64 с двумя слотами прошли 1 698 уникальных проверок за 9 503,55 с. Пропусков, ошибок и повторов не было. У Python, JavaScript, TypeScript, Go и C# совпали все 273 имени инструментов.

| Проверка | Пройдено | Что подтверждено |
| --- | ---: | --- |
| Аргументы и права | 1 365 | В каждом SDK шлюз отклоняет лишний аргумент или запрещает вызов инструмента за пределами графа. Тест сверяет этап и причину отказа. |
| Результат и данные | 135 | Ответы инструментов, списки объектов, календарь, граф, запись и чтение файлов и страниц Wiki с последующим удалением. |
| Продолжение работы | 195 | 105 запросов авторизации Google Workspace, 85 передач команд клиенту и 5 запросов пользователю. |
| Публикация и изоляция | 3 | Одна сборка при трёх одновременных публикациях, восстановление локальной копии по тому же `program_id`, независимые загрузки VM и A2A. |

При подсчёте успешных бизнес-операций исключай отказы и запросы на продолжение. Например, запрос авторизации Google подтверждает, что агент предлагает подключить аккаунт. Изменение данных в Google проверяется отдельно с подключённым аккаунтом.

Для повторения на выделенном узле после `make test-up` выполни оба набора за один запуск. [Сценарии инструментов](../../../tests/sandbox/test_tool_matrix.py) получают имена из каталога во время сбора тестов.

```sh
uv run pytest -n0 --reruns 0 -v \
  tests/sandbox/test_kata_publication.py::test_concurrent_publish_uses_one_builder \
  tests/sandbox/test_kata_publication.py::test_publication_and_isolation \
  tests/sandbox/test_kata_publication.py::test_kata_a2a \
  tests/sandbox/test_tool_matrix.py --junitxml=.sandbox-cache/matrix.xml
uv run python -m scripts.testing.sandbox_coverage .sandbox-cache/matrix.xml
```

Проверка сверяет наблюдения из успешно завершившихся тестов с актуальным каталогом. У каждого инструмента и SDK отдельно проверяется отказ на неверном входе. Сценарию нужен ожидаемый результат, запрос пользователю, OAuth, передача клиенту или отказ на отсутствующем почтовом подключении. Для инструмента, доступного только из графа, проверяется запрет вызова из гостевой программы. Любая пропущенная пара, сбой или пропуск теста приводит к ненулевому коду выхода.

## Проверка публикации 20 декабря 2026 года

На локальном Linux/arm64 с Kata прошли 47 проверок за 589,58 с без повторов. В их числе 35 проверок Files и 12 сценариев с VM. Семь проектов повторно получили тот же `program_id` и обработали по два разных входа. Восьмой сценарий сверил SHA-256 файлов из шести источников внутри VM.

Через Flows проверены вложенные инструменты Ruby, Lua и Node.js. Перед сборкой тест сравнивает имена и размеры загруженных файлов с исходниками, включая `Gemfile` без расширения. После вызова проверяет результат Wiki в следующем запросе модели. Для Cheetah проверены импорт из GitHub и получение данных Wikipedia через FlowUI. Ответы модели задаёт MockLLM.

Длительность прогона включает публикации и сетевые обращения. Для измерения задержки одного вызова и пропускной способности используй [отдельную методику](load.md).

## Результат 14 декабря 2026 года

[Протокол замеров](kata-arm64.json) содержит версии, SHA-256, загрузки ядер и все шесть результатов. Две чистые установки Ubuntu использовали containerd 2.4.3, Kata 4.4.0 и Cloud Hypervisor 54.1. Узел работал на Linux 7.0.0-44, каждая гостевая VM на Linux 6.18.62. Первый стенд опубликовал PHP с Composer Semver. Второй получил архив, восстановил программу при остановленном systemd-resolved и без внешних маршрутов, затем заново собрал проект из локального окружения. Во всех случаях совпал digest программы. Запрос отсутствующего digest завершился ошибкой. После вызовов не осталось задач и контейнеров.

| Сценарий | Старт VM до ready, мс | От назначения до результата, мс |
|---|---:|---:|
| Первая публикация | 12 609 / 11 908 | 1 008 / 1 024 |
| Восстановление | 13 032 / 12 047 | 1 039 / 974 |
| Повторная автономная сборка | 13 002 / 13 595 | 1 667 / 1 194 |

Начало измерения — непосредственно перед резервированием VM на узле. Метка ready поступает от гостевого процесса до передачи входных данных. Время завершения учитывается отдельно. Выборка из двух вызовов на сценарий показывает работоспособность и стоимость вложенной виртуализации. Для p95 и оценки плотности на Linux/amd64 нужен отдельный прогон. Критерии скорости из [плана](implementation.md#133-критерии-производительности) на этом стенде не достигнуты.

Контур проверки начинается с импортированного окружения. Доступ к публичным репозиториям при запуске ему не требуется. В эксперименте исходное окружение с PHP и Composer было подготовлено с использованием уже установленного Docker Desktop и локального кеша. Доставка `runtime.tar`, лицензии пакетов и восстановление всех окружений входят в отдельную приёмку. Подключение к версиям Flows и запуск из редактора здесь не проверяются.
