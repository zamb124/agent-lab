# Рабочее пространство в Linnex

Маркетинг Linnex ведётся в самом Linnex. Одно пространство компании — общее для NetWorkle, Документов и Worktracker (`namespace.mdc`). Модель NetWorkle — системный шаблон `marketing` («Маркетинг», `_SEED_MARKETING` в `apps/networkle/system_templates.py`). Работа с консолью — через браузер ([browser.md](browser.md)), с Документами — через CLI `platform`.

## Модель

| Что | Тип NetWorkle | Поля |
|---|---|---|
| Кампания | `campaign`, подтип задачи | `status`: planned, creative, running, paused, completed, cancelled; `objective`, `budget`, `currency`, `start_date`, `end_date`, `kpi_target` |
| Площадка или свой канал | `channel` | `kind`: email, social, seo, paid, content, event, partner, influencer, pr; `owner_role` |
| Публикация, карточка в каталоге, письмо | `content`, подтип задачи | `format`: article, social_post, video, podcast, landing, email, case_study, whitepaper, infographic; `status`: idea → drafting → in_review → approved → published → archived; `publish_date`, `url` |
| Сегмент аудитории | `audience_segment` | `criteria`, `size_estimate`, `lifecycle_stage`: awareness, consideration, decision, retention, advocacy |
| Источник лидов | `lead_source` | `kind`, `tracking_id` — UTM |
| Бренд-ассет | `asset` | `kind`: logo, template, banner, video, photo, guideline; `url` |
| Издание, подборка, сообщество, событие, каталог | `organization` | описание, сайт, контакт редакции, теги `аутрич`, `подборка`, `сми`, `событие`, `подкаст`, `каталог` |
| Автор, редактор, ведущий | `contact` | роль, контакт, издание |
| Касание | заметка (`note`) | дата, канал, суть, ответ |
| Следующий шаг | задача (`task`) | срок, исполнитель — в парной карточке Worktracker |

Стадию публикации задаёт только `content.status`. Агент публикует только запись в стадии `approved`, которую поставил автор.

## Связи

- `content` → `campaign` и `contact` → `organization`: «Принадлежит» (`belongs_to`).
- `content` → `channel`: «Связан с» (`related_to`).
- Заметка о касании упоминает издание и человека токеном `[@Имя](entity:UUID)`; анализ заметки строит связи сам (`networkle.mdc` § Заметки и AI).
- Задача на следующий шаг — «Продолжение» (`follows_up`) к заметке.

## Документы

Каталог «Маркетинг» в пространстве:

- `accounts.md` — реестр аккаунтов: площадка, URL профиля, владелец, согласие на публикации агентом (дата), статус новичка, ограничения, дата проверки; без паролей, токенов и кодов;
- `faq.md` — факты для ответов в комментариях, утверждены автором;
- `voice-<автор>.md` — голос автора ([writing.md](writing.md) § Протокол автора);
- `brand-facts.md` — факты бренда текущего статуса;
- `presence.md` — матрица присутствия;
- `mentions.md` — журнал упоминаний ([geo.md](geo.md) § Мониторинг упоминаний);
- `ai-visibility.md` — журнал AI-видимости ([geo.md](geo.md) § Протокол AI-видимости);
- черновики `<YYYY-MM-DD>-<площадка>-<тема>.md`.

Команды, у всех `--namespace <namespace>`:

```text
platform docs-catalogs                                 каталоги
platform docs-catalogs --title "Маркетинг"             создать каталог
platform docs-ls                                       документы
platform docs-add <файл> --catalog <catalog_id>        загрузить документ
platform files-get <file_id> --segment documents       метаданные файла
platform files-download <file_id> --segment documents -o <путь>
```

Правка — в Документах: `.md` открывается handler `text` (`office.mdc` § Инварианты), правка в режиме source до 512 КБ. Новая версия после правки автора читается `files-download`.

## Worktracker

- У записи `campaign`, `content` и задачи NetWorkle есть ровно одна парная карточка (`WorkItem` вида `networkle_activity`) на доске подтипа `task:<подтип>`: `NetworkleWorkItemService` (`apps/networkle/services/networkle_work_item_service.py`).
- Статусы `content` и `campaign` не входят в `_STATUS_STATE_MAP` того же файла: карточка создаётся в `open` и за стадией не следует. Агент ведёт её сам: `in_review` — карточка назначена автору со сроком ревью; `published` и `archived` — карточка закрыта.
- Метки карточки: `площадка:<channel>`, `формат:<format>`, `продукт:<ключ>`, `автор:<имя>`.
- Переменные карточки: `utm_campaign`; `erid` — у рекламы.
- Приоритет: P0 → urgent, P1–P2 → high, P3–P4 → normal, P5–P6 → low.

## UTM

```text
utm_source=<площадка>&utm_medium=<формат>&utm_campaign=<кампания>&utm_content=<entity_id записи content>
```

- Латиница, нижний регистр, без пробелов: `utm_source=vc`, `utm_medium=article`, `utm_campaign=launch-ai-studio`.
- `lead_source.tracking_id` хранит пару `utm_source` и `utm_campaign`.
- Реклама — erid в той же ссылке ([legal.md](legal.md) § Маркировка).
- UTM пишутся с первой публикации: их разбирают `seo.visit` (дашборд `21-seo-visibility`), Яндекс Метрика и атрибуция заявок ([toolbox.md](toolbox.md) § Есть).

## Id пространства

Заполняется в `bootstrap` коммитом.

| Ключ | Значение |
|---|---|
| Консоль (origin) | — |
| Компания (поддомен) | — |
| Пространство (`namespace`) | — |
| Каталог Документов «Маркетинг» (`catalog_id`) | — |
| Доска контента Worktracker (URL) | — |
| Контекст CLI (`--name`) | `linnex` |
