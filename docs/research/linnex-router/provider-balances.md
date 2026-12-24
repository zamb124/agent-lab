# Балансы провайдеров

В консоли откройте **Настройки → Балансы провайдеров**. Вкладка показывает счета ИИ и поиска. Платёжный баланс компании в Billing и бюджеты проектов Router сюда не входят.

- Участники `system` видят платформенные счета. Кнопка «Обновить список» запрашивает последний снимок.
- В других компаниях вкладка доступна только администраторам. Здесь видны подключения с собственными ключами компании (BYOK). Остальные участники не видят вкладку и получают отказ при прямом запросе.

## Как проверяются ключи компании

При открытии или повторной загрузке списка сервер проверяет администратора активной компании в OpenFGA. Если снимка ещё нет или прошло 15 минут, сервер отправляет в TaskIQ идентификаторы компании и инициатора. Idle и Search заново проверяют доступ и читают текущие настройки. Публикация результата обновляет открытую вкладку. Закрытая вкладка не инициирует новых проверок.

Для ИИ Router проверяет администратора, задачу или идентификатор подключения, версию зашифрованного ключа и адрес. Поддерживаются OpenRouter, AITUNNEL, DeepInfra, Requesty, BotHub, Hugging Face, Z.AI и Mistral при наличии нужных прав. Для подключения с собственным именем нужен точный стандартный адрес соответствующего API. Для Caila и Yandex нужны дополнительные сведения о плательщике. В профиле BYOK их нет, идентификаторы и секреты платформы не используются. Для поиска поддерживаются те же четыре поставщика, что и у платформы, на стандартных адресах. При отключении или отсутствии ключа компании сборщик не подставляет ключ платформы.

Провайдер может показывать весь счёт, даже если у конкретного ключа есть лимит. При нескольких подключениях к одному счёту остаток может повторяться, поэтому суммы по строкам не складываются. Встроенные ключи ИИ различаются по задаче, пользовательские подключения — по названию. Изменение настроек группы, включая ротацию и удаление ключа, исключает старый снимок из следующего ответа.

## Как проверяются счета платформы

Scheduler запускает сбор при старте и каждые 15 минут. Idle запрашивает счета ИИ через подписанный метод Router. Search использует платформенные подключения поиска. Для каждого провайдера проверяется один счёт. Несколько ключей одного счёта не умножают сумму. По умолчанию используется первый ключ из конфигурации после отбрасывания пустых значений и заглушек. Если ключи относятся к разным счетам, вкладка показывает только первый счёт.

| Поставщик | Метод и авторизация | Что видно на экране |
|---|---|---|
| [OpenRouter](https://openrouter.ai/docs/api/api-reference/credits/get-remaining-credits) | GET /api/v1/credits, Bearer. Для организации требуется ключ управления либо ключ, созданный администратором | Купленные кредиты за вычетом использования в USD. Лимит отдельного ключа и гранты отдельно не прибавляются |
| [AITUNNEL](https://aitunnel.ru/docs/payments) | GET /v1/aitunnel/balance, Bearer | balance в рублях. Поле budget относится к ключу |
| [DeepInfra](https://api.deepinfra.com/openapi.json) | GET /payment/checklist, Bearer со scope billing:read | Знак «≈» отмечает расчётную предоплату в USD. Отрицательный stripe_balance означает кредит. Из него вычитается recent за период после последнего счёта. [Расчёт](https://quotamonitor.com/guides/deepinfra) требует сверки с живым кабинетом |
| [Requesty](https://docs.requesty.ai/api-reference/endpoint/manage-org-get) | GET /v1/manage/org на api-v2.requesty.ai, Bearer с доступом к организации | Поле balance в USD, включая числовые строки. [Постоплата](https://docs.requesty.ai/features/billing) допускает нулевой и отрицательный остаток |
| [BotHub](https://bothub.chat/api/v2/swagger.json) | GET /api/v2/auth/me на bothub.chat, Bearer | Только subscription.balance в [Caps](https://bothub.chat/business). Знак сохраняется. Кредитный лимит не прибавляется. Router отбрасывает остальной профиль |
| [Hugging Face](https://huggingface.co/docs/huggingface_hub/en/package_reference/hf_api#huggingface_hub.HfApi.get_credits) | GET /api/settings/billing/credits на huggingface.co, Bearer с доступом к чтению биллинга | balanceUsd владельца токена по всем продуктам. Счёт организации требует отдельного указания её имени и здесь не запрашивается |
| [Z.AI](https://github.com/yetone/magpie/blob/main/internal/provider/balance.go) | GET /api/biz/account/query-customer-account-report на api.z.ai, Bearer. Сторонняя реализация, метод подтверждён запросом с ключом платформы, стабильный публичный контракт не найден | Только data.availableBalance в USD при success=true и code=200. Замороженные средства и квоты Coding Plan не прибавляются |
| [Mistral](https://docs.mistral.ai/api/endpoint/beta/billing) | GET /v1/billing/budget, X-API-Key | Оценка остатка бюджета API текущего периода в валюте ответа. Из api_budget берём initial_budget × (100 − usage_percentage) / 100. По [спецификации](https://docs.mistral.ai/openapi.yaml) право see_org_inference_usage открывает бюджет организации, без него доступен бюджет места при наличии подписки. Бюджет Vibe и деньги на счёте в расчёт не входят |
| [Caila](https://docs.caila.io/blog/2025/11/25/release/) | GET /api/mlpbilling/account/{id}/balance, MLP-API-KEY | cloudBalance в нанотокенах, один рубль равен 50 000 000 000 нанотокенов. Пересчёт проверен на тестовом ответе |
| [Yandex Cloud](https://yandex.cloud/en/docs/billing/api-ref/BillingAccount/get) | GET /billing/v1/billingAccounts/{id}, Bearer с IAM-токеном и правом чтения платёжного аккаунта | balance и currency. Идентификатор каталога для моделей и ключ Foundation Models не предоставляют платёжный аккаунт |
| [TinyFish](https://docs.tinyfish.ai/account-billing/wallet/api) | GET /v1/wallet на agent.tinyfish.ai, X-API-Key | available_balance в валюте кошелька. Для аккаунтов без Wallet возможен HTTP 404 |
| [Linkup](https://docs.linkup.so/pages/documentation/endpoints/account/balance) | GET /v1/credits/balance, Bearer | balance в кредитах |
| [Serper](https://github.com/Asklear/QuotaRadar/blob/main/docs/providers.md) | GET /account, X-API-KEY. Контракт подтверждён только сторонними интеграциями | Числовой balance в кредитах. Отсутствие поля считается сбоем |
| [Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/usage) | GET /usage, Bearer | Неиспользованные кредиты плана аккаунта, минимум ноль. Отдельно оплачиваемые запросы и лимит ключа в остаток не входят. Ноль не означает запрет дальнейшего поиска |

### Доступ к биллингу

В Helm параметры подключены к frontend и idle-worker. Секреты не заполняются в репозитории. Задачи не выдают права на отправку запросов к моделям или пополнение счёта.

- Выделенный ключ чтения имеет приоритет над ключом модели для OpenRouter, DeepInfra, Requesty и Hugging Face. Переменные `LLM__OPENROUTER__BILLING_API_KEY`, `LLM__DEEPINFRA__BILLING_API_KEY`, `LLM__REQUESTY__BILLING_API_KEY` и `LLM__HUGGINGFACE__BILLING_API_KEY` необязательны. Для Hugging Face нужен доступ Billing → Read billing usage and payment method status.
- Caila требует ключ API и `LLM__CAILA__BILLING_ACCOUNT_ID`.
- Yandex требует `LLM__YANDEX__BILLING_ACCOUNT_ID` и `LLM__YANDEX__BILLING_IAM_TOKEN`. IAM-токен ограничен по времени. Ротация выполняется вне сборщика, оба процесса должны получить обновлённый секрет.

## Что удалось проверить на ключах платформы

24 декабря 2026 года выполнены только запросы чтения из локальной конфигурации платформы. Для 14 из 21 провайдера реализованы автоматические проверки с разным смыслом остатка. Из 13 повторно исследованных поставщиков добавлены шесть. Обычные ключи были настроены у 18 поставщиков. Для 11 из них удалось выполнить запрос. Локальная сетевая политика блокирует обращения к OpenRouter, OpenAI, Google и NVIDIA. Ключи других компаний не использовались. Суммы и содержимое ответов в документации не сохраняются.

| Результат | Поставщики |
|---|---|
| 200, извлечён остаток или оценка | AITUNNEL, BotHub, DeepInfra, Hugging Face, Requesty, Z.AI, Mistral, Linkup, Tavily, TinyFish |
| 403, запрос отклонён | Serper. Причину отказа метод не уточнил |
| Нет данных для реального запроса | OpenRouter без ключа, Caila без ключа и идентификатора счёта, Yandex без идентификатора и IAM-токена |

## Где автоматическое чтение не подтверждено

Для семи поставщиков в открытых контрактах не удалось подтвердить метод получения остатка с доступными платформе правами. Платные запросы к моделям ради диагностики не выполняются. «Проверить в кабинете» означает отсутствие подтверждённого способа автоматической проверки. Доступность корпоративных API зависит от договора.

| Поставщик | Проверенный источник и граница данных |
|---|---|
| [Groq](https://console.groq.com/docs/legal/service-credit-terms) | Service Credits отображаются в консоли. [Расходы и лимиты](https://console.groq.com/docs/spend-limits) не учитывают всю историю пополнений, грантов и списаний |
| [Cerebras](https://inference-docs.cerebras.ai/console/account-billing) | Оставшиеся кредиты доступны в Billing → Overview. Квоты запросов и токенов измеряют пропускную способность |
| [Google Gemini](https://ai.google.dev/gemini-api/docs/billing) | Предоплата доступна в AI Studio. [Cloud Billing REST](https://docs.cloud.google.com/billing/docs/reference/rest) управляет аккаунтами и привязками проектов. [Запрос на API остатка](https://discuss.ai.google.dev/t/feature-request-api-endpoint-to-read-prepay-credit-balance-or-low-balance-alerts/206124) |
| [NVIDIA NIM](https://forums.developer.nvidia.com/t/cannot-find-the-amount-of-credits-left-on-nim-api/337051) | В пробном каталоге NVIDIA отменила систему кредитов. Действуют ограничения частоты вызовов |
| [SambaNova](https://community.sambanova.ai/t/managing-credits/1697) | В консоли доступны сведения о кредитах. [API инференса](https://docs.sambanova.ai/docs/en/api-reference/overview) не даёт подтверждённого метода запроса остатка |
| [OpenAI](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs) | Costs даёт затраты за период. По ним нельзя восстановить [остаток предоплаты](https://help.openai.com/en/articles/8264644-setting-up-and-managing-prepaid-api-billing). В локальной конфигурации ключа нет |
| [Cloud.ru](https://cloud.ru/docs/billing/ug/topics/api-ref) | Consumption API возвращает потребление. [Оповещения](https://cloud.ru/docs/billing/ug/topics/concepts__limit_payment) и пороги расходов не дают остатка лицевого счёта по ключу Foundation Models |

## Как читать статусы

- При отказе провайдера строка показывает причину. Метка «Было» относится ко времени последнего успешного измерения этого подключения. После смены ключа следующее измерение не наследует старую сумму.
- Через 30 минут без проверки данные помечаются устаревшими. Измерение старше суток скрывается. При отсутствии снимка выводится ожидание проверки.
- После публикации снимка в Redis событие компании содержит лишь группу провайдеров. Открытая вкладка читает данные повторно с проверкой OpenFGA. Значения не участвуют в выборе модели, расчётах с клиентами и допуске к Free.
