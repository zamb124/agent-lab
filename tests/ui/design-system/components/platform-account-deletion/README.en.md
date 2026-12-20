# Account deletion request

## Purpose

The user provides an email address for verification. Support checks ownership before deleting the account. The account stays active until confirmation.

## When to use

Use on the support page and in the profile. Pass the account email via the `email` property when available.

## When not to use

Signing out, deleting a company or disabling a single service.

## Public contract

The string property `email` defaults to an empty string. The form submits `frontend/account_deletion_submit` after confirmation. Changing the address clears confirmation.

## Variants and states

Open the `default` variant by selecting the heading. On error the form keeps the email. On acceptance a receipt replaces the form.

## Keyboard and accessibility

Tab to the heading and press Enter. Errors use an `alert` region and the receipt uses a `status` region.

## Mobile

The controls stack vertically. The address field requests an email keyboard.

## Short example

```html
<platform-account-deletion></platform-account-deletion>
```

## Visual demonstration

Expand the section in the gallery. The submit button stays disabled until confirmation. The demonstration ends before sending a request.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-account-deletion/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-account-deletion/playwright.spec.py -v
```
