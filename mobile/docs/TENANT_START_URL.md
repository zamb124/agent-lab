# Tenant, `start_url` и оболочки магазинов

## Контекст

PWA-манифест платформы: [`core/frontend/pwa/manifest.json`](../../core/frontend/pwa/manifest.json) — `start_url` и `scope` задают область установки.

Мультитенантность компаний описана в [`core/frontend/static/lib/utils/tenant-url.js`](../../core/frontend/static/lib/utils/tenant-url.js): поддомены `slug.linnex.io` (primary), `slug.linnex.io` (legacy) и т.д.

## Выбор адреса

Встроенный стартовый документ получает при сборке адрес входа из профиля. Для Agents параметр redirect_uri сохраняет цель Flows. Валидная холодная ссылка на продукт имеет приоритет. Выбор компании и переход на поддомен выполняет веб-интерфейс. Проверки адресов входят в `make mobile-test`.
