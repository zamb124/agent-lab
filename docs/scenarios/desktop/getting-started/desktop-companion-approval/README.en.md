# Approving agent actions in Linnex Desktop

**Purpose:** control the changes the agent makes on your computer.

**Problems solved:** the agent never edits files or runs commands silently — you see the exact diff before execution.

**Result:** a change applies only with your consent; auto mode toggles with one click.

## Step 1. Approval card

When the agent wants to change a file or run a command, a card appears over the window: the tool and the exact change diff. Execution pauses until you decide. Allow permits one action; Reject sends the refusal back and the agent adjusts its plan.

![Approval card](desktop-companion-approval--01-01-approval-card.png)

## Step 2. Turn on auto mode

“Allow everything until restart” turns on auto mode for the current session. The next single change can still be allowed on its own.

![Turn on auto mode](desktop-companion-approval--02-02-allow-everything.png)

## Step 3. Auto mode indicator

“Allow everything until restart” turns on auto mode: the agent acts without pauses and the Auto mode bar in the header reminds you. Changes to sensitive files (keys, .env) still ask. Clicking the bar restores approvals; restarting the app resets the mode.

![Auto mode indicator](desktop-companion-approval--03-03-always-mode-badge.png)

## Step 4. Approvals restored

The auto-mode bar is gone: the next file change asks for permission again.

**Result demonstration.** The file on disk has changed and the window header no longer shows auto mode.

**Summary.** The file changed only with your consent and approvals stay under control.

![Approvals restored](desktop-companion-approval--04-04-approvals-restored.png)
