# Run the agent from inbound email

**What for:** messages to a platform mailbox can start the agent by subject or sender.

**Problems it solves:** orders and invoices arrive by mail — you do not want to read the inbox by hand and start the assistant separately.

**Result:** an email trigger on a chosen mailbox with a subject filter preset is saved.

## Step 1. Open the agent triggers

In the editor menu choose Triggers. An email automatic run listens to a mailbox already connected in platform mail.

![Open the agent triggers](email-orders-trigger--01-email-triggers-modal.png)

## Step 2. Choose Email and set the name

The Email card subscribes the agent to inbound mail. Set an id and the name Order emails. If no mailboxes exist yet, the form offers mail settings — here a mailbox is already prepared.

![Choose Email and set the name](email-orders-trigger--02-email-type-and-name.png)

## Step 3. Pick the mailbox with one click

Click the chip with the mailbox address you need. An active chip means the trigger listens to that mailbox. The default badge marks the primary mailbox.

![Pick the mailbox with one click](email-orders-trigger--03-email-mailbox-selected.png)

## Step 4. Choose a subject filter preset

Presets fill the filter in one click: All mail, subject with order/invoice/alert, or noreply only. Senders and Subject contains can still be edited — empty fields mean every message for the selected mailbox.

![Choose a subject filter preset](email-orders-trigger--04-email-filter-preset.png)
