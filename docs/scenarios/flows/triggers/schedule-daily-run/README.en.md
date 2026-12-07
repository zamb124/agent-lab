# Run the agent on a schedule (cron)

**What for:** configure a daily automatic agent run without manual starts.

**Problems it solves:** an order summary is needed every morning — the schedule starts the assistant at the right hour and timezone.

**Result:** a cron trigger with expression, timezone, and starter text is saved.

## Step 1. Open the agent triggers list

In the Green Garden Assistant editor open the menu and choose Triggers. All automatic runs live here, including schedules.

![Open the agent triggers list](schedule-daily-run--01-triggers-modal-opened.png)

## Step 2. Choose Cron and set the name

Click +, pick the Cron card. The identifier is Latin for the system; the name Daily order summary appears in the list. Leave Enabled on, or the schedule will not fire.

![Choose Cron and set the name](schedule-daily-run--02-cron-type-and-name.png)

## Step 3. Fill schedule, timezone, and starter text

The cron expression 0 9 * * * means every day at 09:00 (minute, hour, day, month, weekday). Timezone Europe/Moscow keeps 09:00 Moscow time, not UTC. Initial text is the phrase the agent starts with, as if someone wrote it in chat.

![Fill schedule, timezone, and starter text](schedule-daily-run--03-cron-fields-filled.png)
