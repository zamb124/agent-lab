# Linnex: что заполнить в Google Play Console

Черновики текстов согласованы с лендингом и [`PLAY_MANUAL.md`](PLAY_MANUAL.md). Primary brand — **Linnex** (`linnex.io`). Privacy Policy URL: `https://linnex.io/policy`. Website: `https://linnex.io`.

Юрлицо оператора (для Developer account / Payments profile):

| Поле | Значение |
|------|----------|
| Название | ООО «ЛАЙНЕКС» |
| ИНН | 9717194941 |
| КПП | 771701001 |
| ОГРН | 1267700280132 |
| Адрес | 129515, Россия, г. Москва, вн.тер.г. муниципальный округ Останкинский, б-р Звёздный, д. 12, к. 1, кв. 48 |

---

## App identity

| Поле | Значение |
|------|----------|
| **applicationId** (package name) | `io.linnex.app` (тот же, что iOS bundle id; не менять после первого релиза). |
| **App name** | [Экспорт ASO](ASO.md) → `linnex/play/<локаль>/title.txt`. |
| **Default language** | Russian (ru-RU). Дополнительно — English (en-US). |
| **Category** | Productivity (основная) или Business. |
| **Tags** | `Productivity`, `Business`, `Communication`. |
| **App icon** (512×512) | [Экспорт ASO](ASO.md) → `linnex/play/icon.png`. |
| **Feature graphic** (1024×500) | [Экспорт ASO](ASO.md) → `linnex/play/feature.png`. |

---

## Main store listing

Для русского и английского языков возьмите `title.txt`, `short_description.txt` и `full_description.txt` из [экспорта ASO](ASO.md). Для Google Play используйте `linnex/play/ru-RU` и `linnex/play/en-US`.

При проверке английской локали учитывайте ограничения клиента.

> The Linnex Android client is a native shell over the platform: sign in, switch companies, check usage and receive native push notifications. Billing is read-only. The app does not offer purchases, balance top-ups or plan changes.

### Tags / Categorization

- Primary category: **Productivity**
- Tags (выбрать из списка Google): **Productivity tools**, **Communication**, **Project management**

---

## Screenshots

- **Phone** — минимум 2, максимум 8. Размеры в `mobile/screens/generated/play_phone_*` (1080×1920 / 1920×1080).
- **7" Tablet** — `mobile/screens/generated/play_tablet7_*` (1200×1920 / 1920×1200).
- **10" Tablet** — `mobile/screens/generated/play_tablet10_*` (1600×2560 / 2560×1600).

Покажите: вход, дашборд, **Sync** (чат), агентов / базу знаний — чтобы было видно ценность приложения, не пустой WebView.

---

## Contact details

| Поле | Черновик |
|------|----------|
| **Website** | `https://linnex.io` |
| **Email** | `info@linnex.io` |
| **Phone** | По желанию |
| **Privacy Policy** | URL вашей страницы политики (тот же, что в App Store Connect и в Setup → App content) |

---

## Data safety (Setup → App content → Data safety)

Опросник Google Play. Чек-лист **что мы собираем**:

- **Account info**: name, email, user IDs — для аутентификации и идентификации в команде
- **Personal info**: profile photo, bio
- **Messages**: сообщения чатов и аудио/видео в Sync
- **Files and docs**: вложения в чатах, документы Knowledge Base / Documents
- **App activity**: in-app actions, flows runs (для аналитики работы агентов)
- **App info and performance**: crash logs, diagnostics
- **Device or other IDs**: FCM registration token (для push)

Перед подачей проверь сбор и передачу каждого типа данных, включая обработку провайдерами ИИ. Входящий трафик приложений использует HTTPS. Для **User can request deletion** сначала проверь раздел «Удалить аккаунт» в профиле и без входа на [странице поддержки](https://linnex.io/support). [Процедура проверки и обработки](../../.cursor/skills/mobile-engineer/release.md).

---

## Build → Release notes (Russian)

```
Первая публичная сборка Linnex для Android: чаты Sync с голосом и видеозвонками, AI-агенты, NetWorkle, база знаний.
Поддержка push-уведомлений (FCM) и App Links на linnex.io.
```

---

## Сопоставление с продуктом (имена из платформы)

| В витрине / в тексте | Смысл |
|----------------------|--------|
| Linnex | Название платформы (primary brand) |
| AI Studio | Конструктор AI-агентов (flows) |
| Sync | Чаты и видеозвонки |
| NetWorkle | NetWorkle / граф контактов |
| Knowledge Base | Документы и семантический поиск |

При необходимости сокращайте под лимиты Google Play.

---

## Поддержка Linnex

Перед публикацией откройте [страницу поддержки](https://linnex.io/support) без входа. Сверьте адрес `info@linnex.io` в карточке с `PlatformBrand.support_email` и ссылкой для письма на странице. При расхождении проверьте настройки бренда и приём письма. Сохраните Package name `io.linnex.app`.
