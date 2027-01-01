<!-- Черновик для DevKG. Текст не отправлен. Перед публикацией автор проверяет пример, дату и формулировки от первого лица. -->

# Почему MCP-клиент видит 33 инструмента, а на первый вызов получает 401

Мне понадобились четыре запроса, чтобы получить от одного сервера и 33 описания инструментов, и отказ в доступе. Все четыре я отправил без пароля и токена.

На странице Linnex в [Toolpulse](https://toolpulse.avanciq.com/s/io-linnex-linnex-9e6c6e/) легко пропустить дату. Листаешь вниз, видишь «Needs sign-in» и 401. Рядом стоит 21 декабря. А если вернуться к началу страницы? Там уже 1 января, 10:03 UTC. Каталог прочитал описания всех 33 инструментов. Столько же насчитал [MCPRush](https://mcprush.com/linnex/linnex-mcp).

Мы в Linnex хотели разобраться, что в таком случае ответить человеку, который тоже получил 401. Спросить, вошёл ли он в свою компанию? Для начала стоит узнать, что именно он послал серверу.

## Что увидит человек без доступа к компании

Предположим, я хочу найти в базе знаний правила возврата товара. Ещё до входа мне полезно знать, есть ли вообще поиск по Wiki, как называется инструмент и какие параметры ему передать. Имя `wiki_search` и описание параметров клиент получает сразу. Сами правила возврата остаются в компании.

Для опыта мне хватило справки. Даже её ответ в Linnex зависит от прав сотрудника. Поэтому в последнем запросе я вызвал `linnex_help` без аргументов. Ни название компании, ни текст документа в запрос не попали.

## Как повторить проверку

Сохраните пример в файл `mcp_read.py`. Для запуска нужны Python 3 и библиотека `httpx`. Если у вас установлен `uv`, выполните команду ниже. Токен для проверки не нужен.

```sh
uv run --with httpx mcp_read.py
```

В примере я читаю первую страницу списка. Сервер Linnex в этом тесте вернул весь список одним ответом в JSON.

```python
import httpx

url = "https://linnex.io/mcp"
headers = {"Accept": "application/json, text/event-stream"}

with httpx.Client(timeout=15, headers=headers) as client:
    def rpc(method, params, number=None):
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            body["id"] = number
        response = client.post(url, json=body)
        print(method, response.status_code)
        return response

    hello = rpc("initialize", {
        "protocolVersion": "2025-11-25",
        "clientInfo": {"name": "catalog-check", "version": "1.0"},
        "capabilities": {}
    }, 1)
    hello.raise_for_status()
    version = hello.json()["result"]["protocolVersion"]
    client.headers["MCP-Protocol-Version"] = version
    if "Mcp-Session-Id" in hello.headers:
        client.headers["Mcp-Session-Id"] = hello.headers["Mcp-Session-Id"]
    rpc("notifications/initialized", {}).raise_for_status()

    tools = rpc("tools/list", {}, 2)
    tools.raise_for_status()
    names = {t["name"] for t in tools.json()["result"]["tools"]}
    print(len(names), sorted(names & {
        "rag_search", "networkle_memory_recall", "wiki_search"
    }))
    if "linnex_help" in names:
        rpc("tools/call", {"name": "linnex_help", "arguments": {}}, 3)
```

## Где искать причину

```text
initialize 200
notifications/initialized 202
tools/list 200
33 ['networkle_memory_recall', 'rag_search', 'wiki_search']
tools/call 401
```

Первого января 2027 года сервер согласовал версию протокола и ответил на уведомление о готовности клиента. На запрос списка я получил все 33 схемы. Среди них нашлись поиск по документам, память проекта и поиск по Wiki. Справка вернула 401.

Если у вас тот же результат, [откройте вход через OAuth в своём MCP-клиенте](https://linnex.io/documentation/mcp/). Выберите компанию, проверьте, какие права вы даёте, и после входа обновите список инструментов.

Если же 401 появился уже при запросе списка, это другая ситуация. Для обращения в поддержку сохраните время проверки, версию протокола, имя метода и код ответа. Ключи и заголовки авторизации оставьте у себя.

Какой именно запрос сделал Toolpulse в декабре, мы не знаем. По одной строке в карточке восстановить ход той проверки нельзя. Теперь при сверке каталогов мы записываем результат каждого шага. Так сразу видно, успел ли клиент получить список до запроса авторизации.

[Создать компанию в Linnex](https://linnex.io/) и попробовать базовые сервисы можно бесплатно. Премиум-модели оплачиваются отдельно.
