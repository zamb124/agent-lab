# Run the agent from an HTTP webhook

**What for:** an external store system can start the agent with a plain HTTP POST.

**Problems it solves:** warehouse or CRM events arrive neither from Telegram nor on a schedule — you need a protected URL with a secret.

**Result:** a webhook with secret, header, IP filter, and mapping is saved.

## Step 1. Open the triggers list

In the editor menu choose Triggers. Create a webhook here alongside schedule and Telegram.

![Open the triggers list](webhook-trigger--01-webhook-triggers-modal.png)

## Step 2. Choose Webhook and set the name

Webhook accepts JSON over HTTP POST (not an A2A chat). Set an id and the name Warehouse events. The endpoint URL appears below — copy it into the external system.

![Choose Webhook and set the name](webhook-trigger--02-webhook-type-and-name.png)

## Step 3. Configure secret, header, and allowed IPs

The secret is the request password — without it the platform rejects the call. Secret header (here Authorization) is the HTTP header name that carries that password. Allowed IPs are address tags; empty means no filter. Ready curl can be copied for a smoke test.

![Configure secret, header, and allowed IPs](webhook-trigger--03-webhook-security-filled.png)
