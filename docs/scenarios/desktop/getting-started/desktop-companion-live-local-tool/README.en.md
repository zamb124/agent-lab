# Live dialogue: the agent reads a file from your computer

**Purpose:** show the full path “chat message → local tool → real file → agent answer” without manually uploading the file.

**Problems solved:** the user works in the familiar platform chat while execution happens on their computer inside the chosen folder.

**Result:** the feed shows the local tool with the file name, and the agent answers from the real file contents.

## Step 1. Live local tool chip

The agent called `local_read`; the companion executed it on the computer and returned the real file contents. These actions are highlighted in the feed: device icon, tool verb and workspace-relative path — you immediately see what is happening on your machine.

![Live local tool chip](desktop-companion-live-local-tool--01-01-live-local-tool-chip.png)

## Step 2. Final answer from the real file

After execution the client automatically returns the result to the same durable platform session, and the agent continues with the file contents. The user does not copy or upload anything manually.

![Final answer from the real file](desktop-companion-live-local-tool--02-02-live-final-answer.png)
