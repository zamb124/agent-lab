# Number field

Increase the quantity from 15 to 16 using the button on the right. You can also type a number directly.

**Component:** `platform-field-number`  
**Variant:** `default`

## Step 1. Find the buttons to the right of the quantity

The quantity is 15. Press + to add one item. Press − to subtract one.

![Step 1](platform-field-number--01-default-visible.png)

## Step 2. Check the new quantity

The quantity is now 16. You can also focus the field and press ↑ or ↓ to adjust it.

![Step 2](platform-field-number--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-number/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-number/playwright.spec.py -v
make ui-doc
```
