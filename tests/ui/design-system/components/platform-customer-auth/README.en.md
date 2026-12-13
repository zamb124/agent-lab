# Customer phone auth

`platform-customer-auth` is imported from `@platform/lib/components/platform-customer-auth.js`. Contract sources: `core/frontend/static/lib/components/platform-customer-auth.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for customer auth. Its contract test verifies: open() → phone step; no session → no auto-confirm.

## When to use

- Use `platform-customer-auth` for the customer auth interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-customer-auth.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-customer-auth` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `apiBase`, `companyId`, `locale`, `colorScheme`.
- Internal render state: `_opened`, `_resolvedTheme`, `_step`, `_phone`, `_methods`, `_challenge`, `_challengeId`, `_code`, `_error`, `_busy`, `_deepLink`, `_oauthUrl`, `_resendIn`.
- Public methods: `close`.
- DOM events emitted by the implementation: `customer-auth-cancelled`, `customer-authenticated`.
- Significant rendered elements: `platform-customer-auth`, `button`, `input`, `img`.

## Variants and states

- `default` — `api-base` = `"/customer-auth-emu"`, `company-id` = `"cmp_emu"`; scenarios: `render`, `interaction`.
- `dark` — `api-base` = `"/customer-auth-emu"`, `company-id` = `"cmp_emu"`, `theme` = `"dark"`; scenarios: `render`.

Contract checks:

- open() → phone step; no session → no auto-confirm.
- open() с живой сессией → customer-authenticated сразу.
- невалидный телефон → error_code_invalid_phone в .err.
- methods: все провайдеры в порядке приоритета, ru-лейблы.
- sms: code step → wrong code → error → right code → authenticated.
- attempts_exceeded: >5 неверных кодов → ошибка.
- emulator (ui=auto) → авто verify direct → customer-authenticated.
- emulator auto + чужой номер → provider_mismatch → ошибка.
- awaiting_contact → внешнее подтверждение → poll → done.
- telegram_contact → awaiting_contact + deep link кнопка.
- back: methods → phone → methods сохраняет номер.
- close() → customer-auth-cancelled.
- overlay click → cancelled + лист закрылся.
- locale=en → английские лейблы.
- oauth method кнопка вызывает /method → awaiting_oauth.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`, `Enter`; this is its keyboard contract. Template accessibility is expressed through `role`, `aria-modal`, `aria-label`, role `dialog`.

## Mobile

The implementation contains responsive rules for `(min-width: 560px)`, `(prefers-reduced-motion: reduce)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-customer-auth');
element["api-base"] = "/customer-auth-emu";
element["company-id"] = "cmp_emu";
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-customer-auth/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-customer-auth/playwright.spec.py -v
```
