# Inspect traces and logs

**What for:** Find a failed run and match workflow steps to log entries.

**Problems it solves:** Match the error time with the log and find the first step with incorrect data.

**Result:** the trace and logs for the last Green Garden Assistant reply are open.

## Step 1. Open the agent chat

Open the Green Garden Assistant chat. After each reply, trace and log buttons are available under the message.

![Open the agent chat](inspect-traces-logs--01-observability-chat-opened.png)

## Step 2. Run the dialog and wait for the reply

Send a customer question and wait for the reply. Each answer can be inspected with traces and logs.

![Run the dialog and wait for the reply](inspect-traces-logs--02-chat-run-complete.png)

## Step 3. Open the last reply trace

Under the agent reply, click the trace icon. A step tree opens showing which blocks ran and how long each step took.

![Open the last reply trace](inspect-traces-logs--03-tracing-modal-open.png)

## Step 4. Open logs for the same reply

**Result demonstration.** Click the logs icon next to the same reply — the system log for that run opens. Traces and logs together show what happened inside the agent.

**Summary.** You can now analyze Green Garden replies using traces and logs after each dialog.

![Open logs for the same reply](inspect-traces-logs--04-logs-modal-open.png)
