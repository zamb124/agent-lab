# Очередь проверок UI Kit

[План](README.md) · [Поведение по ролям](interaction.md) · [Критерии](acceptance.md) · [Живой каталог](../../../../tests/ui/design-system/catalog.yaml)

На срезе 115 тегов, 104 T0 и 11 T1. В каталоге 12 production, 10 backfill и 93 backlog. Для 72 локальных файлов L1 текстовый фильтр нашёл сценарий регистрации, одно `it(`, одно `expect(` и одно `customElements.get(`. В таблице это «рег.». Знак «·» означает, что фильтр не совпал. В том числе проверка может импортироваться из другого файла. Оба случая требуют прочитать фактические утверждения и импорты. Статус в каталоге не заменяет приёмку.

Каждая ссылка ведёт к существующему тесту. Соседние файлы в этом же каталоге — manifest.yaml, playwright.spec.py, README.md и README.en.md. Для каждого тега выполнить [общую матрицу](interaction.md), затем указанный частный сценарий. Если взаимодействие принадлежит родителю, проверять в композиции и не добавлять лишнее событие дочернему элементу. Для неподдерживаемой возможности сначала проверить назначение, согласовать применимость с владельцем и записать эквивалентный сценарий. Предложения не описывают уже работающие функции.

**Закрытие строки** требует ссылки на проверку L1 с наблюдаемым результатом, L2 с реальным вариантом, сравнение тем и целевых способов ввода, проверку потребителя и удалённого дубля. Учитывать результат в существующей карточке и отчётах тестов. Таблица ниже фиксирует исходную выборку. При старте каждого пакета пересчитать разницу с актуальным каталогом, добавить новые теги в работу, снятые подтвердить отсутствием потребителей.


## A. Кнопки, выбор, идентичность · P05 · 8

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-assistant-message-actions](../../../../tests/ui/design-system/components/platform-assistant-message-actions/contract.spec.ts) | T0 backlog | рег. | Активировать одну команду с клавиатуры без hover, сохранить выделение текста, показать отказ у действия |
| [platform-button](../../../../tests/ui/design-system/components/platform-button/contract.spec.ts) | T1 production | · | Удержать, увести, отменить, затем активировать Space и Enter по отдельности. Проверить число команд и геометрию при busy |
| [platform-icon](../../../../tests/ui/design-system/components/platform-icon/contract.spec.ts) | T0 backfill | рег. | Скрыть декоративный глиф от скринридера, проверить имя команды без подписи и стабильность рамки при загрузке |
| [platform-picker-card](../../../../tests/ui/design-system/components/platform-picker-card/contract.spec.ts) | T1 production | · | Выбрать клавиатурой, совместить фокус и отметку выбора, проверить отключённую карточку |
| [platform-segmented-control](../../../../tests/ui/design-system/components/platform-segmented-control/contract.spec.ts) | T1 production | · | Перемещать выбор стрелками по семантике группы, сменить один раз, различать фокус и выбранное |
| [platform-switch](../../../../tests/ui/design-system/components/platform-switch/contract.spec.ts) | T0 backfill | · | Space и клик по подписи переключают по одному разу, отказ возвращает подтверждённое положение |
| [platform-user](../../../../tests/ui/design-system/components/platform-user/contract.spec.ts) | T0 backlog | рег. | Проверить длинное имя и отсутствующий аватар, доступную подпись и сохранение размеров |
| [platform-user-chip](../../../../tests/ui/design-system/components/platform-user-chip/contract.spec.ts) | T0 backlog | · | Снять один выбор с клавиатуры, не открыть профиль, фокус у следующей доступной цели |

## F. Поля и параметры · P06 · 27

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-calendar](../../../../tests/ui/design-system/components/platform-calendar/contract.spec.ts) | T1 production | · | Перейти через границу месяца стрелками, проверить недоступный день и выбор без смены локальной даты |
| [platform-company-variables-panel](../../../../tests/ui/design-system/components/platform-company-variables-panel/contract.spec.ts) | T0 backlog | рег. | Изменить переменную при фоновом обновлении соседней строки, проверить область компании |
| [platform-cron-field](../../../../tests/ui/design-system/components/platform-cron-field/contract.spec.ts) | T0 backlog | · | Ввести ошибочное выражение, исправить с клавиатуры, сверить показ времени и единственный итог |
| [platform-customer-auth](../../../../tests/ui/design-system/components/platform-customer-auth/contract.spec.ts) | T1 production | · | Проверить autofill и вставку, повтор Enter во время запроса, возврат к ошибочному полю |
| [platform-date-picker](../../../../tests/ui/design-system/components/platform-date-picker/contract.spec.ts) | T0 backlog | рег. | Набрать дату вручную, открыть календарь, отменить выбор, проверить сохранение исходного текста |
| [platform-field](../../../../tests/ui/design-system/components/platform-field/contract.spec.ts) | T1 production | · | Переключить схему, проверить отрисовку нужного типа, одно изменение и отсутствие устаревшего значения |
| [platform-field-array](../../../../tests/ui/design-system/components/platform-field-array/contract.spec.ts) | T0 backlog | рег. | Удалить средний элемент, сохранить идентичность соседей и перевести фокус к ближайшему доступному действию |
| [platform-field-boolean](../../../../tests/ui/design-system/components/platform-field-boolean/contract.spec.ts) | T0 backlog | рег. | Переключить через подпись и Space, одно событие на активацию, readonly сохраняет значение |
| [platform-field-date](../../../../tests/ui/design-system/components/platform-field-date/contract.spec.ts) | T0 backlog | рег. | Проверить пустую дату и границу суток при смене часового пояса, ошибка связана с полем |
| [platform-field-enum](../../../../tests/ui/design-system/components/platform-field-enum/contract.spec.ts) | T0 backlog | рег. | Открыть длинный список, отфильтровать и отменить, сохранить выбор при недоступном варианте |
| [platform-field-external-refs](../../../../tests/ui/design-system/components/platform-field-external-refs/contract.spec.ts) | T0 backlog | рег. | Сменить поиск до первого ответа, показать свежий результат, убрать запрещённую ссылку после отзыва |
| [platform-field-number](../../../../tests/ui/design-system/components/platform-field-number/contract.spec.ts) | T0 backlog | рег. | Проверить ± на touch, пределы шага, пустое значение, минус и промежуточную дробную запись |
| [platform-field-object](../../../../tests/ui/design-system/components/platform-field-object/contract.spec.ts) | T0 backlog | рег. | Получить ошибку вложенного свойства, раскрыть родителя, сфокусировать поле и не потерять остальные данные |
| [platform-field-shell](../../../../tests/ui/design-system/components/platform-field-shell/contract.spec.ts) | T1 production | · | Связать подпись, подсказку и ошибку с реальной целью ввода, проверить отсутствие сдвига при валидации |
| [platform-field-string](../../../../tests/ui/design-system/components/platform-field-string/contract.spec.ts) | T0 backlog | рег. | Вставить и отредактировать текст в середине, пережить внешний рендер без потери выделения и IME |
| [platform-field-text](../../../../tests/ui/design-system/components/platform-field-text/contract.spec.ts) | T0 backlog | рег. | Многострочная вставка на телефоне, видимость каретки над клавиатурой, Enter создаёт строку |
| [platform-modal-search-field](../../../../tests/ui/design-system/components/platform-modal-search-field/contract.spec.ts) | T0 backlog | · | Два последовательных запроса, очистка и Escape при вводе. Проверить согласованный порядок выхода |
| [platform-palette-color-picker](../../../../tests/ui/design-system/components/platform-palette-color-picker/contract.spec.ts) | T0 backlog | рег. | Проверить имя и метку выбранного цвета без опоры на цвет, отменить без лишнего события |
| [platform-searchable-combobox](../../../../tests/ui/design-system/components/platform-searchable-combobox/contract.spec.ts) | T0 backfill | · | Проверить active descendant, IME, очистку, запоздалый ответ и закрытие списка без отправки формы |
| [platform-timezone-picker](../../../../tests/ui/design-system/components/platform-timezone-picker/contract.spec.ts) | T0 backlog | · | Найти зону с сезонным временем, закрыть и повторно открыть, хранить идентификатор зоны |
| [platform-variable-input](../../../../tests/ui/design-system/components/platform-variable-input/contract.spec.ts) | T0 backfill | рег. | Вставить ссылку в середину текста с клавиатуры, закрыть подсказки, сохранить каретку и исходный шаблон |
| [platform-variable-resolve-preview](../../../../tests/ui/design-system/components/platform-variable-resolve-preview/contract.spec.ts) | T0 backlog | рег. | Обновить предпросмотр при смене области, исключить показ старого или секретного значения |
| [platform-variable-scopes-editor](../../../../tests/ui/design-system/components/platform-variable-scopes-editor/contract.spec.ts) | T0 backlog | рег. | Сменить область при совпадении имён, явно показать действующий источник и конфликт |
| [platform-variable-secret-policy](../../../../tests/ui/design-system/components/platform-variable-secret-policy/contract.spec.ts) | T0 backlog | рег. | Проверить ограниченную роль, исключить значение секрета из DOM, доступного описания и снимка |
| [platform-variable-value-editor](../../../../tests/ui/design-system/components/platform-variable-value-editor/contract.spec.ts) | T0 backlog | рег. | Сменить тип значения, исправить ошибку преобразования и отменить без ложной записи |
| [platform-variables-panel](../../../../tests/ui/design-system/components/platform-variables-panel/contract.spec.ts) | T0 backlog | рег. | Изменить переменную при фильтрации, вернуться из детали, сохранить фильтр и положение |
| [platform-zone-address-panel](../../../../tests/ui/design-system/components/platform-zone-address-panel/contract.spec.ts) | T0 backlog | рег. | Два адресных запроса и смена зоны, поздний результат не возвращает старый адрес |

## L. Плавающие слои · P02 и P07 · 15

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-bottom-sheet](../../../../tests/ui/design-system/components/platform-bottom-sheet/contract.spec.ts) | T0 backlog | рег. | Начать прокрутку содержимого, прервать жест закрытия, открыть IME, сохранить ввод и доступ к подтверждению |
| [platform-bottom-sheet-stack](../../../../tests/ui/design-system/components/platform-bottom-sheet-stack/contract.spec.ts) | T0 backlog | · | Открыть второй sheet, закрыть дважды во время exit, снять только верхний и сохранить блокировку фона |
| [platform-calendar-modal](../../../../tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts) | T0 backlog | · | Изменить диапазон, отменить Escape, открыть снова, сохранить последнее подтверждённое значение |
| [platform-command-palette](../../../../tests/ui/design-system/components/platform-command-palette/contract.spec.ts) | T0 backlog | · | Открыть поверх формы, начать композицию, отменить ввод, затем палитру, восстановить поле формы |
| [platform-company-variable-editor-modal](../../../../tests/ui/design-system/components/platform-company-variable-editor-modal/contract.spec.ts) | T0 backlog | рег. | Сохранить при отозванном праве, оставить черновик без раскрытия секрета и повторной отправки |
| [platform-confirm-modal](../../../../tests/ui/design-system/components/platform-confirm-modal/contract.spec.ts) | T0 backfill | · | Проверить начальный безопасный фокус и одно подтверждение при удержании Enter, Escape не выполняет действие |
| [platform-emoji-picker](../../../../tests/ui/design-system/components/platform-emoji-picker/contract.spec.ts) | T0 backlog | · | Выбрать с клавиатуры, вернуть фокус и вставить ровно один символ в сохранённую позицию |
| [platform-help-hint](../../../../tests/ui/design-system/components/platform-help-hint/contract.spec.ts) | T0 backfill | · | Открыть по фокусу и касанию, закрыть Escape без потери фокуса, проверить доступное описание |
| [platform-hover-card](../../../../tests/ui/design-system/components/platform-hover-card/contract.spec.ts) | T0 backlog | рег. | Провести указатель к содержимому, проверить удержание, альтернативу по фокусу и закрытие без hover |
| [platform-icon-picker](../../../../tests/ui/design-system/components/platform-icon-picker/contract.spec.ts) | T0 backlog | · | Найти и выбрать клавиатурой, отменить повторный выбор, вернуть фокус на триггер |
| [platform-mail-modal](../../../../tests/ui/design-system/components/platform-mail-modal/contract.spec.ts) | T0 backlog | рег. | Свернуть клавиатуру и закрыть вложенный выбор файла, не потерять черновик письма |
| [platform-menu](../../../../tests/ui/design-system/components/platform-menu/contract.spec.ts) | T0 backlog | · | Открыть стрелкой, пройти отключённый пункт, выбрать один раз и вернуть фокус |
| [platform-modal-stack](../../../../tests/ui/design-system/components/platform-modal-stack/contract.spec.ts) | T0 backfill | · | Модалка, палитра и popover. Одна отмена снимает один уровень, scroll lock освобождается последним |
| [platform-popover](../../../../tests/ui/design-system/components/platform-popover/contract.spec.ts) | T0 backlog | · | Переместить якорь у края окна, изменить viewport, удалить якорь и закрыть без утечки слушателя |
| [platform-user-info-modal](../../../../tests/ui/design-system/components/platform-user-info-modal/contract.spec.ts) | T0 backlog | рег. | Переход между профилями с обратным порядком ответов, возврат к инициатору и защита недоступных данных |

## N. Навигация, таблицы, рабочая область · P07 · 17

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-bottom-nav](../../../../tests/ui/design-system/components/platform-bottom-nav/contract.spec.ts) | T0 backlog | · | Сменить вкладку и вернуться системным Back, проверить текущий пункт, safe area и зоны соседей |
| [platform-breadcrumbs](../../../../tests/ui/design-system/components/platform-breadcrumbs/contract.spec.ts) | T0 backfill | рег. | Сузить цепочку с длинными именами, открыть предка как ссылку, вернуться к тому же узлу |
| [platform-data-table-host](../../../../tests/ui/design-system/components/platform-data-table-host/contract.spec.ts) | T0 backlog | рег. | Сортировка и push при выбранной строке, горизонтальное перемещение только в таблице, восстановление по ID |
| [platform-filter-bar](../../../../tests/ui/design-system/components/platform-filter-bar/contract.spec.ts) | T1 production | · | Снять один фильтр клавиатурой, сверить запрос, счётчик, сброс курсора и возврат из детали |
| [platform-mail-calendar-rail](../../../../tests/ui/design-system/components/platform-mail-calendar-rail/contract.spec.ts) | T0 backlog | рег. | Выбрать дату и свернуть узкую панель, после возврата сохранить дату и контекст письма |
| [platform-notification-manager](../../../../tests/ui/design-system/components/platform-notification-manager/contract.spec.ts) | T0 backlog | · | Получить дубликат события, прочитать уведомление на второй сессии, синхронизировать счётчик один раз |
| [platform-resizable-split](../../../../tests/ui/design-system/components/platform-resizable-split/contract.spec.ts) | T0 backlog | · | Изменить ширину мышью и клавишами, прервать drag, пройти 640 в обе стороны без потери выбранной записи |
| [platform-service-sidebar](../../../../tests/ui/design-system/components/platform-service-sidebar/contract.spec.ts) | T0 backlog | · | Свернуть и вернуть навигацию после смены маршрута, показать активный пункт и доступное имя |
| [platform-service-switcher-sheet](../../../../tests/ui/design-system/components/platform-service-switcher-sheet/contract.spec.ts) | T0 backlog | рег. | Сменить сервис на телефоне, закрыть sheet один раз, проверить Back и возврат к исходному объекту |
| [platform-services-launcher](../../../../tests/ui/design-system/components/platform-services-launcher/contract.spec.ts) | T0 backlog | рег. | Открыть доступный сервис с клавиатуры и исключить недоступный после смены компании |
| [platform-services-modal](../../../../tests/ui/design-system/components/platform-services-modal/contract.spec.ts) | T0 backlog | рег. | Открыть каталог, сменить доступный набор сервисов, закрыть к исходному триггеру |
| [platform-shell-page](../../../../tests/ui/design-system/components/platform-shell-page/contract.spec.ts) | T0 backlog | · | Холодный и повторный переход, проверить первый кадр, фокус заголовка и восстановление истории |
| [platform-sidebar](../../../../tests/ui/design-system/components/platform-sidebar/contract.spec.ts) | T0 backlog | рег. | Смена плотности и ширины, сохранить фокус, раскрытие и область прокрутки |
| [platform-sidebar-namespace-select](../../../../tests/ui/design-system/components/platform-sidebar-namespace-select/contract.spec.ts) | T0 backlog | рег. | Сменить пространство при запоздалом ответе, исключить показ данных предыдущего контекста |
| [platform-sidebar-nav-tree](../../../../tests/ui/design-system/components/platform-sidebar-nav-tree/contract.spec.ts) | T0 backlog | рег. | Раскрыть, перейти в деталь и вернуться на глубину дерева с тем же активным узлом |
| [platform-top-bar](../../../../tests/ui/design-system/components/platform-top-bar/contract.spec.ts) | T0 backlog | рег. | Проверить длинное название, системные края, одновременную доступность возврата и основного действия |
| [platform-tree](../../../../tests/ui/design-system/components/platform-tree/contract.spec.ts) | T0 backlog | · | Стрелки, Home и End, удалить активный узел, проверить прогнозируемый следующий фокус |

## W. WorkItem · P03 и P08 · 6

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-work-item-badge](../../../../tests/ui/design-system/components/platform-work-item-badge/contract.spec.ts) | T0 backlog | · | Изменить статус на второй сессии, проверить текстовую метку и отсутствие сдвига строки |
| [platform-work-item-board](../../../../tests/ui/design-system/components/platform-work-item-board/contract.spec.ts) | T0 backlog | рег. | Переместить две карточки независимо и одну повторно, сверить отказ, push, клавиатуру и последний исход |
| [platform-work-item-detail](../../../../tests/ui/design-system/components/platform-work-item-detail/contract.spec.ts) | T0 backlog | рег. | Подтвердить B, принять C, проверить совпадение с доской и отсутствие воскресшего намерения B |
| [platform-work-item-picker](../../../../tests/ui/design-system/components/platform-work-item-picker/contract.spec.ts) | T0 production | · | Отозвать доступ к выбранной задаче перед привязкой, не создавать ссылку и сохранить ввод |
| [platform-work-item-preview](../../../../tests/ui/design-system/components/platform-work-item-preview/contract.spec.ts) | T0 backlog | рег. | Быстрый переход A → B, запоздалый ответ A не заменяет B, удаление снимает превью |
| [platform-work-item-row](../../../../tests/ui/design-system/components/platform-work-item-row/contract.spec.ts) | T0 backlog | · | Открыть из соседнего сервиса, выполнить команду строки без двойного открытия и вернуть фокус |

## D. Файлы и просмотр · P08 · 13

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-document-binary-viewer](../../../../tests/ui/design-system/components/platform-document-binary-viewer/contract.spec.ts) | T0 backlog | рег. | Открыть неподдерживаемый тип и проверить разрешённый выход, после отзыва доступа убрать содержимое |
| [platform-document-image-viewer](../../../../tests/ui/design-system/components/platform-document-image-viewer/contract.spec.ts) | T0 backlog | рег. | Сменить файл пока грузится предыдущий, исключить подмену кадра, проверить масштаб и возврат |
| [platform-document-media-viewer](../../../../tests/ui/design-system/components/platform-document-media-viewer/contract.spec.ts) | T0 backlog | рег. | Пауза при закрытии и при отзыве права, позднее событие загрузки не запускает проигрыватель |
| [platform-document-text-viewer](../../../../tests/ui/design-system/components/platform-document-text-viewer/contract.spec.ts) | T0 backlog | рег. | Открыть длинную строку и большой текст, проверить выделение, перенос и безопасное отображение разметки |
| [platform-document-viewer-host](../../../../tests/ui/design-system/components/platform-document-viewer-host/contract.spec.ts) | T0 backlog | рег. | Последовательно сменить типы документа, проверить ровно один просмотрщик и освобождение предыдущего |
| [platform-file-attachments](../../../../tests/ui/design-system/components/platform-file-attachments/contract.spec.ts) | T0 backlog | рег. | Добавить два вложения, отклонить одно, повторить его отдельно без второй копии успешного |
| [platform-file-card](../../../../tests/ui/design-system/components/platform-file-card/contract.spec.ts) | T0 backfill | рег. | Отличить открытие от меню карточки. Длинное имя и ошибка не перекрывают вторичную команду |
| [platform-file-picker-modal](../../../../tests/ui/design-system/components/platform-file-picker-modal/contract.spec.ts) | T0 backlog | · | Сменить папку, выбрать файл, отозвать доступ до подтверждения, вернуться без ложного выбора |
| [platform-file-row](../../../../tests/ui/design-system/components/platform-file-row/contract.spec.ts) | T0 backlog | рег. | Клик по внутренней команде не открывает файл, прогресс не сдвигает цель, фокус виден |
| [platform-file-table](../../../../tests/ui/design-system/components/platform-file-table/contract.spec.ts) | T0 backlog | рег. | Загрузка следующей страницы и переименование при сортировке, сохранить выделение и прокрутку по ID |
| [platform-file-viewer-modal](../../../../tests/ui/design-system/components/platform-file-viewer-modal/contract.spec.ts) | T0 backlog | · | Закрыть вложенное меню, затем просмотрщик. При удалённом триггере вернуть фокус в список |
| [platform-mail-html-body](../../../../tests/ui/design-system/components/platform-mail-html-body/contract.spec.ts) | T0 backlog | рег. | Проверить изоляцию стилей письма, длинную ссылку и переход фокуса через границу документа |
| [platform-onlyoffice-host](../../../../tests/ui/design-system/components/platform-onlyoffice-host/contract.spec.ts) | T0 backlog | рег. | Открыть документ, потерять права, проверить завершение сессии редактора и доступный выход в список |

## E. Редакторы, ассистент, ввод медиа · P09 · 13

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-agent-plan](../../../../tests/ui/design-system/components/platform-agent-plan/contract.spec.ts) | T0 backlog | · | Обновить один шаг во время чтения другого, сохранить раскрытие и фокус, не повторять озвучивание всего плана |
| [platform-audio-message-player](../../../../tests/ui/design-system/components/platform-audio-message-player/contract.spec.ts) | T0 backlog | рег. | Начать воспроизведение, сменить источник во время загрузки, старый звук и таймер прекращаются |
| [platform-code-editor](../../../../tests/ui/design-system/components/platform-code-editor/contract.spec.ts) | T0 backlog | рег. | Ввод через IME, Tab внутри редактора, выход клавиатурой, смена темы и сохранение каретки |
| [platform-json-editor](../../../../tests/ui/design-system/components/platform-json-editor/contract.spec.ts) | T1 production | · | Промежуточно сломать JSON, получить позицию ошибки, исправить без сброса текста и скролла |
| [platform-json-tree](../../../../tests/ui/design-system/components/platform-json-tree/contract.spec.ts) | T1 production | · | Раскрыть глубокий путь и обновить соседнее значение, сохранить раскрытие и навигацию стрелками |
| [platform-llm-config-editor](../../../../tests/ui/design-system/components/platform-llm-config-editor/contract.spec.ts) | T0 backlog | · | Сменить модель при несовместимом параметре, показать несовместимость до отправки и не терять допустимые значения |
| [platform-llm-context-editor](../../../../tests/ui/design-system/components/platform-llm-context-editor/contract.spec.ts) | T0 backlog | рег. | Изменить один источник при пересчёте контекста, устаревший ответ не заменяет новый выбор |
| [platform-markdown-editor](../../../../tests/ui/design-system/components/platform-markdown-editor/contract.spec.ts) | T0 backlog | рег. | Переключить просмотр и редактирование на длинном тексте, сохранить позицию и несохранённый ввод |
| [platform-rag-retrieval-panel](../../../../tests/ui/design-system/components/platform-rag-retrieval-panel/contract.spec.ts) | T0 backlog | рег. | Выполнить новый поиск до завершения старого, скрыть отозванный источник и сохранить запрос |
| [platform-rich-editor](../../../../tests/ui/design-system/components/platform-rich-editor/contract.spec.ts) | T0 backlog | рег. | Вызвать форматирование при выделении и IME, сохранить диапазон и единичную историю отмены |
| [platform-schema-editor](../../../../tests/ui/design-system/components/platform-schema-editor/contract.spec.ts) | T0 backlog | рег. | Изменить вложенную схему, перейти к ошибке и сохранить раскрытие незатронутых секций |
| [platform-schema-parameter-card](../../../../tests/ui/design-system/components/platform-schema-parameter-card/contract.spec.ts) | T0 backlog | рег. | Переименовать параметр с конфликтом имени, не менять идентичность и порядок соседей |
| [platform-voice-dictation](../../../../tests/ui/design-system/components/platform-voice-dictation/contract.spec.ts) | T0 backlog | рег. | Отказать в разрешении, затем прервать запись, остановить поток и исключить двойную вставку после resume |

## V. Чтение, данные и визуализация · P09 · 16

| Тег и L1 | Срез | Фильтр | Специальная проверка |
|---|---|---|---|
| [platform-animated-number](../../../../tests/ui/design-system/components/platform-animated-number/contract.spec.ts) | T0 backlog | рег. | Прервать двумя новыми значениями, показать последнее без изменения ширины и сразу при reduce |
| [platform-deployment-version](../../../../tests/ui/design-system/components/platform-deployment-version/contract.spec.ts) | T0 backlog | рег. | Проверить длинную версию на узком экране и доступность полного значения без наведения |
| [platform-echarts-host](../../../../tests/ui/design-system/components/platform-echarts-host/contract.spec.ts) | T0 backlog | рег. | Изменить размер панели и тему во время обновления данных, сверить число экземпляров и доступное значение |
| [platform-elapsed-time](../../../../tests/ui/design-system/components/platform-elapsed-time/contract.spec.ts) | T1 production | · | Свернуть окно и вернуться, восстановить время без серии миганий, остановить обновления после удаления |
| [platform-empty-state](../../../../tests/ui/design-system/components/platform-empty-state/contract.spec.ts) | T0 backlog | · | Различить первую загрузку, пустой результат фильтра, отсутствие доступа и ошибку, проверить единственный следующий шаг |
| [platform-island](../../../../tests/ui/design-system/components/platform-island/contract.spec.ts) | T0 backlog | рег. | Сравнить вложенную группу и самостоятельную поверхность, убрать лишнюю тень и ложный курсор |
| [platform-log-viewer](../../../../tests/ui/design-system/components/platform-log-viewer/contract.spec.ts) | T0 backlog | рег. | Просматривать историю во время потока, удержать позицию, вернуться к концу явной командой |
| [platform-mermaid-host](../../../../tests/ui/design-system/components/platform-mermaid-host/contract.spec.ts) | T0 backlog | рег. | Последовательно показать некорректную и корректную схему, восстановить рендер и доступный текст |
| [platform-metric-card](../../../../tests/ui/design-system/components/platform-metric-card/contract.spec.ts) | T0 backfill | рег. | Отличить ноль от отсутствия данных, сохранить разряды, не выдавать статическую метрику за кнопку |
| [platform-mini-bar-chart](../../../../tests/ui/design-system/components/platform-mini-bar-chart/contract.spec.ts) | T0 backlog | рег. | Ноль, одинаковые величины и выброс, проверить подписи и чтение без цвета |
| [platform-span-attributes-viewer](../../../../tests/ui/design-system/components/platform-span-attributes-viewer/contract.spec.ts) | T0 backlog | · | Длинный вложенный атрибут, перенос, копирование допустимого значения и отсутствие утечки скрытых данных |
| [platform-sparkline](../../../../tests/ui/design-system/components/platform-sparkline/contract.spec.ts) | T0 backlog | рег. | Одна точка и ряд с пропусками, представить тенденцию доступным текстом |
| [platform-spinner](../../../../tests/ui/design-system/components/platform-spinner/contract.spec.ts) | T0 backlog | рег. | Быстрый ответ без вспышки, медленный с доступным статусом, reduce без вращения |
| [platform-trace-viewer](../../../../tests/ui/design-system/components/platform-trace-viewer/contract.spec.ts) | T0 backlog | · | Получить новые спаны при выбранном узле, сохранить масштаб, положение и связь с деталями |
| [platform-viz-host](../../../../tests/ui/design-system/components/platform-viz-host/contract.spec.ts) | T0 backlog | рег. | Сменить тип визуализации и данные одновременно, освободить старый ресурс и показать понятное пустое состояние |
| [platform-map](../../../../tests/ui/design-system/components/platform-map/contract.spec.ts) | T0 backlog | рег. | Панорамирование, прокрутка страницы и отмена жеста не конфликтуют. Смена размера сохраняет выбор |
