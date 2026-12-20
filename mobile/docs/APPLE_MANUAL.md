# Apple: что и где заполнять вручную (iOS / App Store)

Конспект по экранам **Apple Developer** и **App Store Connect**. Тексты витрины, скриншоты и метаданные вводятся **только в веб-интерфейсе** App Store Connect (или через **Transporter** для билдов) — отдельного конвейера в репозитории нет.

**Поля и черновики текстов под Платформу:** [`APP_STORE_LINNEX.md`](APP_STORE_LINNEX.md).

---

## 1. Учётная запись и программа

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 1.1 | [developer.apple.com/account](https://developer.apple.com/account) | Войти под Apple ID владельца команды. |
| 1.2 | Раздел **Membership** / участие в программе | Убедиться, что активна **Apple Developer Program** (платная подписка). Без неё публикации в App Store нет. |
| 1.3 | **Agreements** (соглашения на странице аккаунта) | Открыть все пункты со статусом вроде **Action required** / **Review** и **принять** обновлённые соглашения программы. |

---

## 2. Сертификаты, идентификаторы, профили (Developer)

Путь: [developer.apple.com/account/resources](https://developer.apple.com/account/resources/identifiers/list) — меню **Certificates, Identifiers & Profiles** (часто «Certificates, IDs & Profiles»).

### 2.1 Identifiers (App ID)

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 2.1.1 | **Identifiers** → **+** | Тип **App IDs** → **App**. |
| 2.1.2 | **Bundle ID** выберите явный (Explicit). Скопируйте ID из [каталога](../config/products.json). Он должен совпадать в Xcode, Capacitor и Android. Для Linnex Agents это `io.linnex.agents.app`. |
| 2.1.3 | Возможности (Capabilities) | Включить то, что реально использует **нативный** код: **Push Notifications**, **Associated Domains**. **Sign in with Apple** на App ID — только если есть нативный вход Apple; **веб-логин Apple** внутри WKWebView настраивается через **Services ID** + домен/return URL у Apple, не через «Primary App ID». |

Для каждого приложения также нужны отдельные идентификаторы и профили расширений `<bundle>.NotificationService` и `<bundle>.LiveTimer`. До отправки проверь наличие обоих расширений в архиве и совпадение их версии и номера сборки с приложением. [Проверки уведомлений](PUSH_PARITY.md).

### 2.1a Services ID (Sign in with Apple для веба, OAuth на бэкенде)

Нужно для App Review 4.8, когда в приложении (Capacitor) показывается веб-форма входа с Apple.

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 2.1a.1 | **Identifiers** → **+** | Тип **Services IDs**. Identifier = **Services ID** (например `app.linnex.io`) — это значение **`client_id`** в `auth.providers.apple` на сервере. |
| 2.1a.2 | У Services ID → **Sign in with Apple** → **Configure** | Primary App ID — приложение iOS; **Domains and Subdomains** — публичный домен (например `linnex.io`); **Return URLs** — ровно **`https://linnex.io/auth/callback/apple`** (без завершающего слэша; должен совпадать с тем, что отдаёт фронтовый сервис при старте OAuth). |
| 2.1a.3 | **Keys** → ключ **Sign in with Apple** | Создать ключ, скачать **один раз** файл `.p8`, сохранить **Key ID** и **Team ID**. Содержимое `.p8` — в секретах как **`apple_private_key`** (в JSON строка с `\n`). |

### 2.2 Сертификаты

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 2.2.1 | **Certificates** | Для разработки: **Apple Development**. Для выпуска в Store: **Apple Distribution** (через Xcode часто создаётся автоматически через «Automatically manage signing»). |
| 2.2.2 | Создание CSR | На Mac: **Keychain Access** → запрос на сертификат → загрузить в портал, скачать `.cer`, установить. |

### 2.3 Устройства (для Ad Hoc / Development)

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 2.3.1 | **Devices** | UDID тестовых iPhone/iPad (из Xcode, Finder или устройства). Для TestFlight через App Store Connect отдельная регистрация не нужна для каждого устройства. |

### 2.4 Provisioning Profiles

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 2.4.1 | **Profiles** | Профиль **App Store** (Distribution) привязывают к App ID и сертификату Distribution. При автоподписи в Xcode многие шаги делает Xcode. |

---

## 3. App Store Connect — общее

Сайт: [appstoreconnect.apple.com](https://appstoreconnect.apple.com)

### 3.1 Соглашения, налоги, банк

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 3.1.1 | **Business** / **Agreements, Tax, and Banking** (название может чуть отличаться по локали) | Подписать **Paid Applications Agreement**, если будут платные приложения или покупки в приложении. |
| 3.1.2 | Тот же раздел | Заполнить **налоговую форму** и **банковские реквизиты**, если планируется продажа или выплаты. Для бесплатного приложения без IAP часть пунктов может быть не нужна — смотреть подсказки Apple. |

### 3.2 Пользователи и доступ

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 3.2.1 | **Users and Access** | Пригласить коллег с ролями (Admin, App Manager, Developer и т.д.). |
| 3.2.2 | **Integrations** → **App Store Connect API** | Скопировать **Issuer ID** (сверху страницы). Ключи API нужны только если позже автоматизируете CI; для ручной работы в браузере не обязательны. |
| 3.2.3 | **Team Keys** | При необходимости **Generate API Key**, скачать `.p8` **один раз** и хранить вне репозитория. |

---

## 4. Приложение в App Store Connect

### 4.1 Создание записи приложения

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 4.1.1 | **My Apps** → **+** → **New App** | Платформа: **iOS**. Имя на витрине, основной язык, **Bundle ID** из п. 2.1, SKU (внутренний артикул). |
| 4.1.2 | После создания | Открыть приложение — слева разделы **App Information**, **Pricing and Availability**, **App Privacy** и т.д. |

### 4.2 App Information (общая информация)

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 4.2.1 | **App Information** | Категории (основная и дополнительная), при необходимости **Content Rights**. |
| 4.2.2 | **Age Rating** (часто отдельный поток анкеты) | Ответить на вопросы про контент — получится возрастной рейтинг. |

### 4.3 App Privacy (конфиденциальность)

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 4.3.1 | **App Privacy** | Указать, какие данные собираются, зачем, связаны ли с пользователем. Должно соответствовать реальному приложению и URL политики конфиденциальности, который укажете на странице версии. |

### 4.4 Версия iOS (Prepare for Submission)

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 4.4.1 | **iOS App** → версия (**Prepare for Submission**) | **Screenshots** — загрузить требуемые размеры (6.7", др. по правилам Apple). |
| 4.4.2 | Та же версия | **Promotional Text**, **Description**, **Keywords**, **Support URL**, **Marketing URL** — заполнить в формах. |
| 4.4.3 | **Build** | Прикрепить сборку из **TestFlight** (билд загрузить из Xcode или **Transporter**). |
| 4.4.4 | **General App Information** | Контакты для ревью, при необходимости демо-аккаунт. |
| 4.4.5 | **App Review Information** | Заметки для модератора, тестовый логин если приложение закрытое. |
| 4.4.6 | Отправка на ревью | После заполнения обязательных полей. |

---

## 5. TestFlight

| Шаг | Где | Что сделать |
|-----|-----|-------------|
| 5.1 | **TestFlight** у приложения | После загрузки билда дождаться обработки Apple. |
| 5.2 | **Internal testing** | Быстрая проверка с коллегами. |
| 5.3 | **External testing** | При необходимости **Beta App Review** для внешних тестеров. |

---

## 6. Частый порядок действий

1. Соглашения и аккаунт Developer Program (п. 1).  
2. App ID и подпись под Bundle ID (п. 2).  
3. Создать приложение в **My Apps** (п. 4.1).  
4. Заполнить **App Information**, **Privacy**, рейтинг (п. 4.2–4.3).  
5. Собрать билд в Xcode → загрузить в App Store Connect → **TestFlight** (п. 5).  
6. На странице версии **Prepare for Submission** загрузить скриншоты и тексты вручную (п. 4.4).  
7. Отправить на ревью.  

Точные названия кнопок могут меняться; ориентир — [документация Apple](https://developer.apple.com/documentation/).
