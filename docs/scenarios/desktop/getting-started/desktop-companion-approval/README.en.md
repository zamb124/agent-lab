# Approving agent actions in Linnex Desktop

**Purpose:** control every sensitive agent action on your computer.

**Problems solved:** the agent never runs commands or modifies files silently — every destructive action requires your explicit consent.

**Result:** you see the command or the change diff before execution and decide — approve or reject.

## Step 1. Approval card

When the agent wants to run a command or modify a file, a card appears over the chat: tool name and the exact change diff or command text. Execution is blocked until you decide. Approve allows this one action; Reject sends the refusal back and the agent adjusts its plan.

![Approval card](desktop-companion-approval--01-01-approval-card.png)

## Step 2. Action approved

Once decided, the card disappears and the agent continues: execution happens inside the workspace under core enforcement. Nothing happens silently — every sensitive action is visible in the chat feed.

![Action approved](desktop-companion-approval--02-02-approved.png)
