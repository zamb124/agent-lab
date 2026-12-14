# Числовое поле

Увеличьте количество с 15 до 16 кнопкой справа. Для точного ввода можно набрать число с клавиатуры.

**Component:** `platform-field-number`  
**Variant:** `default`

## Шаг 1. Найдите кнопки справа от количества

Сейчас в поле 15. Чтобы добавить одну единицу, нажмите «+». Кнопка «−» уменьшает количество.

![Step 1](platform-field-number--01-default-visible.png)

## Шаг 2. Проверьте новое количество

Теперь в поле 16. Для следующей правки можно поставить курсор в поле и нажать ↑ или ↓.

![Step 2](platform-field-number--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-number/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-number/playwright.spec.py -v
make ui-doc
```
