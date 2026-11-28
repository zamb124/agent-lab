# How to insert a ready-made code example into a node

**What for:** this guide shows how to insert a ready-made verified example into node code — no need to memorize platform methods.

**Problems it solves:** an empty editor is intimidating and reading docs is slow. The examples library shows working scenarios — HTTP requests, files, tool calls — with descriptions and previews, and inserts the code right into the editor.

**Result:** the example is inserted at the editor cursor and is ready to run.

## Step 1. Откройте библиотеку примеров

В редакторе кода ноды найдите в шапке справа кнопку «Примеры» с иконкой блёстки — рядом с кнопкой документации. Она открывает библиотеку готовых проверенных сценариев для текущего языка ноды.

![Откройте библиотеку примеров](code-examples-library--01-examples-button-in-toolbar.png)

## Step 2. Выберите категорию или найдите пример поиском

Слева — категории примеров с количеством, по центру — карточки примеров выбранной категории, сверху — поиск по названию, описанию и даже коду. Популярные примеры отмечены звёздочкой и идут первыми.

![Выберите категорию или найдите пример поиском](code-examples-library--02-examples-modal-three-columns.png)

## Step 3. Изучите пример в подробном предпросмотре

Нажмите на карточку примера: справа появятся его описание, теги и полный код с подсветкой синтаксиса — можно спокойно прочитать, что именно делает пример, прежде чем вставлять. Например, «HTTP GET и разбор JSON» запрашивает внешний API через платформенный http-неймспейс с защитой от SSRF.

![Изучите пример в подробном предпросмотре](code-examples-library--03-example-detail-with-code-preview.png)

## Step 4. Код вставлен в позицию курсора

Пример вставлен ровно туда, где стоял курсор, — окружение вашего кода сохранено. Дальше пример можно редактировать как обычный код: подстановка методов платформы и типизация args/state работают сразу, без перезапуска. Кнопка «Проверка» в шапке валидирует результат на живом runner.

![Код вставлен в позицию курсора](code-examples-library--04-example-inserted-at-cursor.png)
