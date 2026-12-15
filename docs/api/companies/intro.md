Чтобы создать компанию, выберите свободный поддомен и передайте его вместе с названием компании.

## Возможности

- Создание новых компаний с уникальным субдоменом
- Проверка доступности slug для субдомена
- Получение списка компаний текущего пользователя
- Управление доступом участников компании system

## Аутентификация

Для запроса передайте токен пользователя в cookie `auth_token`.

## Примеры

### Создание компании

```bash
curl -X POST https://linnex.io/api/companies \
  -H "Content-Type: application/json" \
  -H "Cookie: auth_token=your_token" \
  -d '{
    "name": "My Company",
    "slug": "my-company"
  }'
```


### Проверка slug

```bash
curl -X POST https://linnex.io/api/companies/check-slug \
  -H "Content-Type: application/json" \
  -d '{
    "slug": "my-company"
  }'
```
