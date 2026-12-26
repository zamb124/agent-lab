# Очередь проверок UI Kit

[План](README.md) · [Поведение по ролям](interaction.md) · [Критерии](acceptance.md) · [Живой каталог](../../../../tests/ui/design-system/catalog.yaml)

В исходной выборке было 115 тегов, 104 T0 и 11 T1. В каталоге числились 12 production, 10 backfill и 93 backlog. Для 72 локальных файлов L1 текстовый фильтр нашёл сценарий регистрации, одно `it(`, одно `expect(` и одно `customElements.get(`. В колонке «Первый фильтр» это «рег.». Знак «·» означает, что фильтр не совпал. В том числе проверка может импортироваться из другого файла. Оба случая требуют прочитать фактические утверждения и импорты. Статус в каталоге не заменяет приёмку.

После снятия неиспользуемого тега осталось 114 компонентов. С добавлением формы удаления учётной записи в каталоге снова 115 действующих тегов. Окно связанной задачи стало 116-м компонентом. Ссылки на тег ведут к первому действующему тесту в каталоге. В колонке «L1 сейчас» учтены импорты. У всех 116 контрактов есть дополнительные утверждения. «В файле» означает, что у контракта есть собственный сценарий, «импорт» ведёт к тесту потребителя или компонента. Эта колонка не показывает результат специальной проверки из последнего столбца. [Журнал](progress.md) фиксирует сценарии последних 25 контрактов и пределы проверки. В [каталоге компонентов](../../../../tests/ui/design-system/components) у каждого тега есть manifest.yaml, playwright.spec.py, README.md и README.en.md. Для каждого тега выполнить [общую матрицу](interaction.md), затем указанный частный сценарий. Если взаимодействие принадлежит родителю, проверять в композиции и не добавлять лишнее событие дочернему элементу. Для неподдерживаемой возможности сначала проверить назначение, согласовать применимость с владельцем и записать эквивалентный сценарий. Предложения не описывают уже работающие функции.

**Закрытие строки** требует ссылки на проверку L1 с наблюдаемым результатом, L2 с реальным вариантом, сравнение тем и целевых способов ввода, проверку потребителя и удалённого дубля. Учитывать результат в существующей карточке и отчётах тестов. Таблица ниже фиксирует исходную выборку. При старте каждого пакета пересчитать разницу с актуальным каталогом, добавить новые теги в работу, снятые подтвердить отсутствием потребителей.


## A. Кнопки, выбор, идентичность · P05 · 7 действующих

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| ~~platform-assistant-message-actions~~ | T0 backlog | снят | — | В исходном срезе был только на витрине. [Причина удаления](progress.md) |
| [platform-button](../../../../tests/frontend_core/browser/components/platform-button.spec.ts) | T1 production | · | импорт | Удержать, увести, отменить, затем активировать Space и Enter по отдельности. Проверить число команд и геометрию при busy |
| [platform-icon](../../../../tests/frontend_core/browser/components/platform-icon.spec.ts) | T0 backfill | рег. | импорт | Скрыть декоративный глиф от скринридера, проверить имя команды без подписи и стабильность рамки при загрузке |
| [platform-picker-card](../../../../tests/frontend_core/browser/components/platform-picker-card.spec.ts) | T1 production | · | импорт | Выбрать клавиатурой, совместить фокус и отметку выбора, проверить отключённую карточку |
| [platform-segmented-control](../../../../tests/frontend_core/browser/components/platform-segmented-control.spec.ts) | T1 production | · | импорт | Перемещать выбор стрелками по семантике группы, сменить один раз, различать фокус и выбранное |
| [platform-switch](../../../../tests/ui/design-system/components/platform-switch/contract.spec.ts) | T0 backfill | · | в файле | Space и клик по подписи переключают по одному разу, отказ возвращает подтверждённое положение |
| [platform-user](../../../../tests/ui/design-system/components/platform-user/contract.spec.ts) | T0 backlog | рег. | в файле | Проверить длинное имя и отсутствующий аватар, доступную подпись и сохранение размеров |
| [platform-user-chip](../../../../tests/frontend_core/browser/components/platform-user-chip.spec.ts) | T0 backlog | · | импорт | Открыть профиль один раз пробелом. Перейти по ссылке счётчика в Worktracker без открытия профиля. Не раскрыть ID отсутствующего пользователя |

## F. Поля и параметры · P06 · 28

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| [platform-account-deletion](../../../../tests/frontend_core/browser/components/platform-account-deletion.spec.ts) | T0 production | добавлен | импорт | Проверить публичную форму и профиль на тестовом транспорте. Смена контакта, явное подтверждение, повторное нажатие при отправке и сверка квитанции |
| [platform-calendar](../../../../tests/ui/design-system/components/platform-calendar/contract.spec.ts) | T1 production | · | в файле | Перейти через границу месяца стрелками, проверить недоступный день и выбор без смены локальной даты |
| [platform-company-variables-panel](../../../../tests/frontend_core/browser/components/platform-variable-editing.spec.ts) | T0 backlog | рег. | импорт | Изменить переменную при фоновом обновлении соседней строки, проверить область компании |
| [platform-cron-field](../../../../tests/frontend_core/browser/components/platform-cron-field.spec.ts) | T0 backlog | · | импорт | Ввести ошибочное выражение, исправить с клавиатуры, сверить показ времени и единственный итог |
| [platform-customer-auth](../../../../tests/ui/design-system/components/platform-customer-auth/contract.spec.ts) | T1 production | · | в файле | Проверить autofill и вставку, повтор Enter во время запроса, возврат к ошибочному полю |
| [platform-date-picker](../../../../tests/frontend_core/browser/components/date-picker-dialog.spec.ts) | T0 backlog | рег. | импорт | Открыть календарь с клавиатуры, отменить изменение, сохранить исходную дату и вернуть фокус на кнопку |
| [platform-field](../../../../tests/frontend_core/browser/components/control-matrix.spec.ts) | T1 production | · | импорт | Переключить схему, проверить отрисовку нужного типа, одно изменение и отсутствие устаревшего значения |
| [platform-field-array](../../../../tests/ui/design-system/components/platform-field-array/contract.spec.ts) | T0 backlog | рег. | в файле | Удалить средний элемент, сохранить идентичность соседей и перевести фокус к ближайшему доступному действию |
| [platform-field-boolean](../../../../tests/ui/design-system/components/platform-field-boolean/contract.spec.ts) | T0 backlog | рег. | в файле | Переключить через подпись и Space, одно событие на активацию, readonly сохраняет значение |
| [platform-field-date](../../../../tests/ui/design-system/components/platform-field-date/contract.spec.ts) | T0 backlog | рег. | в файле | Проверить пустую дату и границу суток при смене часового пояса, ошибка связана с полем |
| [platform-field-enum](../../../../tests/ui/design-system/components/platform-field-enum/contract.spec.ts) | T0 backlog | рег. | в файле | Открыть длинный список, отфильтровать и отменить, сохранить выбор при недоступном варианте |
| [platform-field-external-refs](../../../../tests/ui/design-system/components/platform-field-external-refs/contract.spec.ts) | T0 backlog | рег. | в файле | Сохранить ноль, не менять связи в режиме редактирования и убрать прежние данные при смене записи |
| [platform-field-number](../../../../tests/ui/design-system/components/platform-field-number/contract.spec.ts) | T0 backlog | рег. | в файле | Проверить ± на touch, пределы шага, пустое значение, минус и промежуточную дробную запись |
| [platform-field-object](../../../../tests/ui/design-system/components/platform-field-object/contract.spec.ts) | T0 backlog | рег. | в файле | Сохранить форматирование и выделение JSON после проверки. Не отправить невалидный черновик и очистить его при смене записи |
| [platform-field-shell](../../../../tests/frontend_core/browser/components/fields.spec.ts) | T1 production | · | импорт | Связать подпись, подсказку и ошибку с реальной целью ввода, проверить отсутствие сдвига при валидации |
| [platform-field-string](../../../../tests/ui/design-system/components/platform-field-string/contract.spec.ts) | T0 backlog | рег. | в файле | Вставить и отредактировать текст в середине, пережить внешний рендер без потери выделения и IME |
| [platform-field-text](../../../../tests/ui/design-system/components/platform-field-text/contract.spec.ts) | T0 backlog | рег. | в файле | Многострочная вставка на телефоне, видимость каретки над клавиатурой, Enter создаёт строку |
| [platform-modal-search-field](../../../../tests/frontend_core/browser/components/platform-modal-search-field.spec.ts) | T0 backlog | · | импорт | Два последовательных запроса, очистка и Escape при вводе. Проверить согласованный порядок выхода |
| [platform-palette-color-picker](../../../../tests/frontend_core/browser/components/palette-color-opacity.spec.ts) | T0 backlog | рег. | импорт | Проверить имя и метку выбранного цвета без опоры на цвет, отменить без лишнего события |
| [platform-searchable-combobox](../../../../tests/frontend_core/browser/components/platform-searchable-combobox.spec.ts) | T0 backfill | · | импорт | Проверить active descendant, IME, очистку, запоздалый ответ и закрытие списка без отправки формы |
| [platform-timezone-picker](../../../../tests/frontend_core/browser/components/platform-timezone-picker.spec.ts) | T0 backlog | · | импорт | Найти зону с сезонным временем, закрыть и повторно открыть, хранить идентификатор зоны |
| [platform-variable-input](../../../../tests/frontend_core/browser/components/platform-variable-input.spec.ts) | T0 backfill | рег. | импорт | Вставить ссылку в середину текста с клавиатуры, закрыть подсказки, сохранить каретку и исходный шаблон |
| [platform-variable-resolve-preview](../../../../tests/frontend_core/browser/components/platform-variable-editing.spec.ts) | T0 backlog | рег. | импорт | Обновить предпросмотр при смене области, исключить показ старого или секретного значения |
| [platform-variable-scopes-editor](../../../../tests/frontend_core/browser/components/platform-variable-editing.spec.ts) | T0 backlog | рег. | импорт | Сменить область при совпадении имён, явно показать действующий источник и конфликт |
| [platform-variable-secret-policy](../../../../tests/frontend_core/browser/components/platform-variable-editing.spec.ts) | T0 backlog | рег. | импорт | Проверить ограниченную роль, исключить значение секрета из DOM, доступного описания и снимка |
| [platform-variable-value-editor](../../../../tests/frontend_core/browser/components/platform-variable-editing.spec.ts) | T0 backlog | рег. | импорт | Сменить тип значения, исправить ошибку преобразования и отменить без ложной записи |
| [platform-variables-panel](../../../../tests/frontend_core/browser/components/platform-variable-editing.spec.ts) | T0 backlog | рег. | импорт | Изменить переменную при фильтрации, вернуться из детали, сохранить фильтр и положение |
| [platform-zone-address-panel](../../../../tests/frontend_core/browser/components/platform-zone-editor.spec.ts) | T0 backlog | рег. | импорт | Два адресных запроса и смена зоны, поздний результат не возвращает старый адрес |

## L. Плавающие слои · P02 и P07 · 15

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| [platform-bottom-sheet](../../../../tests/ui/design-system/components/platform-bottom-sheet/contract.spec.ts) | T0 backlog | рег. | в файле | Начать прокрутку содержимого, прервать жест закрытия, открыть IME, сохранить ввод и доступ к подтверждению |
| [platform-bottom-sheet-stack](../../../../tests/frontend_core/browser/components/platform-bottom-sheet-stack.spec.ts) | T0 backlog | · | импорт | Открыть второй sheet, закрыть дважды во время exit, снять только верхний и сохранить блокировку фона |
| [platform-calendar-modal](../../../../tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts) | T0 backlog | · | в файле | Изменить диапазон, отменить Escape, открыть снова, сохранить последнее подтверждённое значение |
| [platform-command-palette](../../../../tests/frontend_core/browser/components/platform-command-palette.spec.ts) | T0 backlog | · | импорт | Открыть поверх формы, начать композицию, отменить ввод, затем палитру, восстановить поле формы |
| [platform-company-variable-editor-modal](../../../../tests/frontend_core/browser/components/platform-variable-editing.spec.ts) | T0 backlog | рег. | импорт | Сохранить при отозванном праве, оставить черновик без раскрытия секрета и повторной отправки |
| [platform-confirm-modal](../../../../tests/ui/design-system/components/platform-confirm-modal/contract.spec.ts) | T0 backfill | · | в файле | Проверить начальный безопасный фокус и одно подтверждение при удержании Enter, Escape не выполняет действие |
| [platform-emoji-picker](../../../../tests/frontend_core/browser/components/platform-emoji-picker.spec.ts) | T0 backlog | · | импорт | Выбрать с клавиатуры, вернуть фокус и вставить ровно один символ в сохранённую позицию |
| [platform-help-hint](../../../../tests/frontend_core/browser/components/platform-help-hint.spec.ts) | T0 backfill | · | импорт | Открыть по фокусу и касанию, закрыть Escape без потери фокуса, проверить доступное описание |
| [platform-hover-card](../../../../tests/frontend_core/browser/components/platform-task-surfaces.spec.ts) | T0 backlog | рег. | импорт | Провести указатель к содержимому, проверить удержание, альтернативу по фокусу и закрытие без hover |
| [platform-icon-picker](../../../../tests/frontend_core/browser/components/platform-icon-picker.spec.ts) | T0 backlog | · | импорт | Найти и выбрать клавиатурой, отменить повторный выбор, вернуть фокус на триггер |
| [platform-mail-modal](../../../../tests/frontend_core/browser/components/platform-mail-navigation.spec.ts) | T0 backlog | рег. | импорт | Свернуть клавиатуру и закрыть вложенный выбор файла, не потерять черновик письма |
| [platform-menu](../../../../tests/frontend_core/browser/components/platform-menu.spec.ts) | T0 backlog | · | импорт | Открыть стрелкой, пройти отключённый пункт, выбрать один раз и вернуть фокус |
| [platform-modal-stack](../../../../tests/frontend_core/browser/components/platform-modal-stack.spec.ts) | T0 backfill | · | импорт | Модалка, палитра и popover. Одна отмена снимает один уровень, scroll lock освобождается последним |
| [platform-popover](../../../../tests/frontend_core/browser/components/platform-popover.spec.ts) | T0 backlog | · | импорт | Переместить якорь у края окна, изменить viewport, удалить якорь и закрыть без утечки слушателя |
| [platform-user-info-modal](../../../../tests/frontend_core/browser/components/platform-user-info-modal.spec.ts) | T0 backlog | рег. | импорт | Переход между профилями с обратным порядком ответов, возврат к инициатору и защита недоступных данных |

## N. Навигация, таблицы, рабочая область · P07 · 17

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| [platform-bottom-nav](../../../../tests/ui/design-system/components/platform-bottom-nav/contract.spec.ts) | T0 backlog | · | в файле | Сменить вкладку и вернуться системным Back, проверить текущий пункт, safe area и зоны соседей |
| [platform-breadcrumbs](../../../../tests/frontend_core/browser/components/platform-breadcrumbs.spec.ts) | T0 backfill | рег. | импорт | Сузить цепочку с длинными именами, открыть предка как ссылку, вернуться к тому же узлу |
| [platform-data-table-host](../../../../tests/frontend_core/browser/components/platform-table-editing.spec.ts) | T0 backlog | рег. | импорт | Сортировка и push при выбранной строке, горизонтальное перемещение только в таблице, восстановление по ID |
| [platform-filter-bar](../../../../tests/frontend_core/browser/components/platform-filter-bar.spec.ts) | T1 production | · | импорт | Снять один фильтр клавиатурой, сверить запрос, счётчик, сброс курсора и возврат из детали |
| [platform-mail-calendar-rail](../../../../tests/frontend_core/browser/components/platform-mail-navigation.spec.ts) | T0 backlog | рег. | импорт | Выбрать дату и свернуть узкую панель, после возврата сохранить дату и контекст письма |
| [platform-notification-manager](../../../../tests/frontend_core/browser/components/platform-notification-manager.spec.ts) | T0 backlog | · | импорт | Получить дубликат события, прочитать уведомление на второй сессии, синхронизировать счётчик один раз |
| [platform-resizable-split](../../../../tests/frontend_core/browser/components/platform-resizable-split.spec.ts) | T0 backlog | · | импорт | Изменить ширину мышью и клавишами, прервать drag, пройти 640 в обе стороны без потери выбранной записи |
| [platform-service-sidebar](../../../../tests/ui/design-system/components/platform-service-sidebar/contract.spec.ts) | T0 backlog | · | в файле | Свернуть и вернуть навигацию после смены маршрута, показать активный пункт и доступное имя |
| [platform-service-switcher-sheet](../../../../tests/frontend_core/browser/components/service-switcher-title-tracking.spec.ts) | T0 backlog | рег. | импорт | Сменить сервис на телефоне, закрыть sheet один раз, проверить Back и возврат к исходному объекту |
| [platform-services-launcher](../../../../tests/frontend_core/browser/components/platform-service-shell.spec.ts) | T0 backlog | рег. | импорт | Открыть доступный сервис с клавиатуры и исключить недоступный после смены компании |
| [platform-services-modal](../../../../tests/frontend_core/browser/components/platform-service-shell.spec.ts) | T0 backlog | рег. | импорт | Открыть каталог, сменить доступный набор сервисов, закрыть к исходному триггеру |
| [platform-shell-page](../../../../tests/frontend_core/browser/components/platform-shell-page.spec.ts) | T0 backlog | · | импорт | Холодный и повторный переход, проверить первый кадр, фокус заголовка и восстановление истории |
| [platform-sidebar](../../../../tests/frontend_core/browser/components/platform-service-shell.spec.ts) | T0 backlog | рег. | импорт | Смена плотности и ширины, сохранить фокус, раскрытие и область прокрутки |
| [platform-sidebar-namespace-select](../../../../tests/frontend_core/browser/components/namespace-select-tracking.spec.ts) | T0 backlog | рег. | импорт | Сменить пространство при запоздалом ответе, исключить показ данных предыдущего контекста |
| [platform-sidebar-nav-tree](../../../../tests/frontend_core/browser/components/platform-service-shell.spec.ts) | T0 backlog | рег. | импорт | Раскрыть, перейти в деталь и вернуться на глубину дерева с тем же активным узлом |
| [platform-top-bar](../../../../tests/frontend_core/browser/components/platform-service-shell.spec.ts) | T0 backlog | рег. | импорт | Проверить длинное название, системные края, одновременную доступность возврата и основного действия |
| [platform-tree](../../../../tests/frontend_core/browser/components/platform-tree.spec.ts) | T0 backlog | · | импорт | Стрелки, Home и End, удалить активный узел, проверить прогнозируемый следующий фокус |

## W. WorkItem · P03 и P08 · 7

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| [platform-work-item-badge](../../../../tests/frontend_core/browser/components/platform-work-item-badge.spec.ts) | T0 backlog | · | импорт | Изменить статус на второй сессии, проверить текстовую метку и отсутствие сдвига строки |
| [platform-work-item-board](../../../../tests/frontend_core/browser/components/platform-task-surfaces.spec.ts) | T0 backlog | рег. | импорт | Переместить две карточки независимо и одну повторно, сверить отказ, push, клавиатуру и последний исход |
| [platform-work-item-detail](../../../../tests/frontend_core/browser/components/platform-task-surfaces.spec.ts) | T0 backlog | рег. | импорт | Подтвердить B, принять C, проверить совпадение с доской и отсутствие воскресшего намерения B |
| [platform-work-item-modal](../../../../tests/frontend_core/browser/components/platform-work-item-modal.spec.ts) | T0 production | · | импорт | Открыть из двух разных сервисов, закрыть только верхнее окно, вернуть фокус к источнику и проверить смену компании |
| [platform-work-item-picker](../../../../tests/ui/design-system/components/platform-work-item-picker/contract.spec.ts) | T0 production | · | в файле | Отозвать доступ к выбранной задаче перед привязкой, не создавать ссылку и сохранить ввод |
| [platform-work-item-preview](../../../../tests/frontend_core/browser/components/platform-task-surfaces.spec.ts) | T0 backlog | рег. | импорт | Быстрый переход A → B, запоздалый ответ A не заменяет B, удаление снимает превью |
| [platform-work-item-row](../../../../tests/ui/design-system/components/platform-work-item-row/contract.spec.ts) | T0 backlog | · | в файле | Открыть из соседнего сервиса, выполнить команду строки без двойного открытия и вернуть фокус |

## D. Файлы и просмотр · P08 · 13

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| [platform-document-binary-viewer](../../../../tests/frontend_core/browser/components/document-viewers.spec.ts) | T0 backlog | рег. | импорт | Открыть неподдерживаемый тип и проверить разрешённый выход, после отзыва доступа убрать содержимое |
| [platform-document-image-viewer](../../../../tests/frontend_core/browser/components/document-viewers.spec.ts) | T0 backlog | рег. | импорт | Сменить файл пока грузится предыдущий, исключить подмену кадра, проверить масштаб и возврат |
| [platform-document-media-viewer](../../../../tests/frontend_core/browser/components/document-viewers.spec.ts) | T0 backlog | рег. | импорт | Пауза при закрытии и при отзыве права, позднее событие загрузки не запускает проигрыватель |
| [platform-document-text-viewer](../../../../tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts) | T0 backlog | рег. | импорт | Открыть длинную строку и большой текст, проверить выделение, перенос и безопасное отображение разметки |
| [platform-document-viewer-host](../../../../tests/frontend_core/browser/components/document-viewers.spec.ts) | T0 backlog | рег. | импорт | Последовательно сменить типы документа, проверить ровно один просмотрщик и освобождение предыдущего |
| [platform-file-attachments](../../../../tests/ui/design-system/components/platform-file-attachments/contract.spec.ts) | T0 backlog | рег. | в файле | Добавить два вложения, отклонить одно, повторить его отдельно без второй копии успешного |
| [platform-file-card](../../../../tests/frontend_core/browser/components/platform-file-card.spec.ts) | T0 backfill | рег. | импорт | Отличить открытие от меню карточки. Длинное имя и ошибка не перекрывают вторичную команду |
| [platform-file-picker-modal](../../../../tests/frontend_core/browser/components/platform-file-picker-modal.spec.ts) | T0 backlog | · | импорт | Сменить папку, выбрать файл, отозвать доступ до подтверждения, вернуться без ложного выбора |
| [platform-file-row](../../../../tests/frontend_core/browser/components/platform-file-row.spec.ts) | T0 backlog | рег. | импорт | Клик по внутренней команде не открывает файл, прогресс не сдвигает цель, фокус виден |
| [platform-file-table](../../../../tests/ui/design-system/components/platform-file-table/contract.spec.ts) | T0 backlog | рег. | в файле | Загрузка следующей страницы и переименование при сортировке, сохранить выделение и прокрутку по ID |
| [platform-file-viewer-modal](../../../../tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts) | T0 backlog | · | импорт | Закрыть вложенное меню, затем просмотрщик. При удалённом триггере вернуть фокус в список |
| [platform-mail-html-body](../../../../tests/frontend_core/browser/components/platform-mail-html-body.spec.ts) | T0 backlog | рег. | импорт | Проверить изоляцию стилей письма, длинную ссылку и переход фокуса через границу документа |
| [platform-onlyoffice-host](../../../../tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts) | T0 backlog | рег. | импорт | Открыть документ, потерять права, проверить завершение сессии редактора и доступный выход в список |

## E. Редакторы, ассистент, ввод медиа · P09 · 13

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| [platform-agent-plan](../../../../tests/ui/design-system/components/platform-agent-plan/contract.spec.ts) | T0 backlog | · | в файле | Обновить один шаг во время чтения другого, сохранить раскрытие и фокус, не повторять озвучивание всего плана |
| [platform-audio-message-player](../../../../tests/frontend_core/browser/components/platform-media-surfaces.spec.ts) | T0 backlog | рег. | импорт | Начать воспроизведение, сменить источник во время загрузки, старый звук и таймер прекращаются |
| [platform-code-editor](../../../../tests/frontend_core/browser/flows/code-editor-scroll.spec.ts) | T0 backlog | рег. | импорт | Ввод через IME, Tab внутри редактора, выход клавиатурой, смена темы и сохранение каретки |
| [platform-json-editor](../../../../tests/ui/design-system/components/platform-json-editor/contract.spec.ts) | T1 production | · | в файле | Промежуточно сломать JSON, получить позицию ошибки, исправить без сброса текста и скролла |
| [platform-json-tree](../../../../tests/ui/design-system/components/platform-json-tree/contract.spec.ts) | T1 production | · | в файле | Раскрыть глубокий путь и обновить соседнее значение, сохранить раскрытие и навигацию стрелками |
| [platform-llm-config-editor](../../../../tests/ui/design-system/components/platform-llm-config-editor/contract.spec.ts) | T0 backlog | · | в файле | Сменить модель при несовместимом параметре, показать несовместимость до отправки и не терять допустимые значения |
| [platform-llm-context-editor](../../../../tests/frontend_core/browser/flows/llm-context-editor.spec.ts) | T0 backlog | рег. | импорт | Изменить один источник при пересчёте контекста, устаревший ответ не заменяет новый выбор |
| [platform-markdown-editor](../../../../tests/frontend_core/browser/components/platform-markdown-editor.spec.ts) | T0 backlog | рег. | импорт | Переключить просмотр и редактирование на длинном тексте, сохранить позицию и несохранённый ввод |
| [platform-rag-retrieval-panel](../../../../tests/frontend_core/browser/components/platform-parameter-editing.spec.ts) | T0 backlog | рег. | импорт | Выполнить новый поиск до завершения старого, скрыть отозванный источник и сохранить запрос |
| [platform-rich-editor](../../../../tests/frontend_core/browser/components/platform-rich-editor.spec.ts) | T0 backlog | рег. | импорт | Вызвать форматирование при выделении и IME, сохранить диапазон и единичную историю отмены |
| [platform-schema-editor](../../../../tests/frontend_core/browser/components/platform-schema-editor.spec.ts) | T0 backlog | рег. | импорт | Изменить вложенную схему, перейти к ошибке и сохранить раскрытие незатронутых секций |
| [platform-schema-parameter-card](../../../../tests/frontend_core/browser/components/platform-parameter-editing.spec.ts) | T0 backlog | рег. | импорт | Переименовать параметр с конфликтом имени, не менять идентичность и порядок соседей |
| [platform-voice-dictation](../../../../tests/frontend_core/browser/components/platform-voice-dictation.spec.ts) | T0 backlog | рег. | импорт | Отказать в разрешении, затем прервать запись, остановить поток и исключить двойную вставку после resume |

## V. Чтение, данные и визуализация · P09 · 16

| Компонент | Срез | Первый фильтр | L1 сейчас | Специальная проверка |
|---|---|---|---|---|
| [platform-animated-number](../../../../tests/frontend_core/browser/components/progress.spec.ts) | T0 backlog | рег. | импорт | Прервать двумя новыми значениями, показать последнее без изменения ширины и сразу при reduce |
| [platform-deployment-version](../../../../tests/frontend_core/browser/components/platform-media-surfaces.spec.ts) | T0 backlog | рег. | импорт | Проверить длинную версию на узком экране и доступность полного значения без наведения |
| [platform-echarts-host](../../../../tests/frontend_core/browser/components/platform-media-surfaces.spec.ts) | T0 backlog | рег. | импорт | Изменить размер панели и тему во время обновления данных, сверить число экземпляров и доступное значение |
| [platform-elapsed-time](../../../../tests/ui/design-system/components/platform-elapsed-time/contract.spec.ts) | T1 production | · | в файле | Свернуть окно и вернуться, восстановить время без серии миганий, остановить обновления после удаления |
| [platform-empty-state](../../../../tests/ui/design-system/components/platform-empty-state/contract.spec.ts) | T0 backlog | · | в файле | Различить первую загрузку, пустой результат фильтра, отсутствие доступа и ошибку, проверить единственный следующий шаг |
| [platform-island](../../../../tests/frontend_core/browser/components/platform-island.spec.ts) | T0 backlog | рег. | импорт | Сравнить вложенную группу и самостоятельную поверхность, убрать лишнюю тень и ложный курсор |
| [platform-log-viewer](../../../../tests/frontend_core/browser/flows/observability-modals-polling.spec.ts) | T0 backlog | рег. | импорт | Просматривать историю во время потока, удержать позицию, вернуться к концу явной командой |
| [platform-mermaid-host](../../../../tests/frontend_core/browser/components/platform-media-surfaces.spec.ts) | T0 backlog | рег. | импорт | Последовательно показать некорректную и корректную схему, восстановить рендер и доступный текст |
| [platform-metric-card](../../../../tests/frontend_core/browser/components/progress.spec.ts) | T0 backfill | рег. | импорт | Отличить ноль от отсутствия данных, сохранить разряды, не выдавать статическую метрику за кнопку |
| [platform-mini-bar-chart](../../../../tests/ui/design-system/components/platform-mini-bar-chart/contract.spec.ts) | T0 backlog | рег. | в файле | Ноль, одинаковые величины и выброс, проверить подписи и чтение без цвета |
| [platform-span-attributes-viewer](../../../../tests/frontend_core/browser/components/platform-span-attributes-viewer.spec.ts) | T0 backlog | · | импорт | Длинный вложенный атрибут, перенос, копирование допустимого значения и отсутствие утечки скрытых данных |
| [platform-sparkline](../../../../tests/ui/design-system/components/platform-sparkline/contract.spec.ts) | T0 backlog | рег. | в файле | Одна точка и ряд с пропусками, представить тенденцию доступным текстом |
| [platform-spinner](../../../../tests/ui/design-system/components/platform-spinner/contract.spec.ts) | T0 backlog | рег. | в файле | Быстрый ответ без вспышки, медленный с доступным статусом, reduce без вращения |
| [platform-trace-viewer](../../../../tests/frontend_core/browser/components/platform-trace-viewer.spec.ts) | T0 backlog | · | импорт | Получить новые спаны при выбранном узле, сохранить масштаб, положение и связь с деталями |
| [platform-viz-host](../../../../tests/frontend_core/browser/components/platform-viz-host.spec.ts) | T0 backlog | рег. | импорт | Сменить тип визуализации и данные одновременно, освободить старый ресурс и показать понятное пустое состояние |
| [platform-map](../../../../tests/frontend_core/browser/components/platform-map.spec.ts) | T0 backlog | рег. | импорт | Панорамирование, прокрутка страницы и отмена жеста не конфликтуют. Смена размера сохраняет выбор |
