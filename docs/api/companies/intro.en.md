Use the companies API to list the companies you belong to, check a subdomain and create a company. Requests use the signed-in user's `auth_token` cookie.

## Choose a subdomain

Check availability before submitting the form. Use the same slug when creating the company.

```bash
curl -X POST https://linnex.io/api/companies/check-slug \
  -H 'Content-Type: application/json' \
  -H "Cookie: auth_token=${AUTH_TOKEN}" \
  -d '{"slug":"my-company"}'
```

## Create the company

```bash
curl -X POST https://linnex.io/api/companies \
  -H 'Content-Type: application/json' \
  -H "Cookie: auth_token=${AUTH_TOKEN}" \
  -d '{"name":"My Company","slug":"my-company"}'
```
