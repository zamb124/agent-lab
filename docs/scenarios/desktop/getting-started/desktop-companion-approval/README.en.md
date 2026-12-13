# Approving agent actions in Linnex Desktop

**Purpose:** control the changes the agent makes on your computer.

**Problems solved:** inspect the exact lines that will change in a report before approving an edit.

**Result:** approve an edit in the selected folder and restore approval prompts.

## Step 1. Approval card

When the agent wants to change a file or run a command, a card appears over the window: the tool and the exact change diff. Execution pauses until you decide. Allow permits one action; Reject sends the refusal back and the agent adjusts its plan.

![Approval card](desktop-companion-approval--01-01-approval-card.png)

## Step 2. Turn on auto mode

Choose Allow for one edit. To let the agent continue working in the selected folder without repeated prompts, select Allow in this folder until restart.

![Turn on auto mode](desktop-companion-approval--02-02-allow-everything.png)

## Step 3. Auto mode indicator

The Auto mode bar at the top of the window shows that the permission is active. Deletions, uploads to Files and changes to sensitive files still require approval. Click the bar to restore prompts. Restarting the app also turns off auto mode.

![Auto mode indicator](desktop-companion-approval--03-03-always-mode-badge.png)

## Step 4. Approvals restored

The auto-mode bar is gone: the next file change asks for permission again.

**Result demonstration.** The file on disk has changed and the window header no longer shows auto mode.

**Summary.** The file changed only with your consent and approvals stay under control.

![Approvals restored](desktop-companion-approval--04-04-approvals-restored.png)
