# The agent works with files on your computer

**Purpose:** the agent reads and edits files right on your computer — inside the workspace folder.

**Problems solved:** no uploads to the chat, and leaving the folder is blocked in the app core.

**Result:** changes land in real files on disk after your approval.

## Step 1. The agent reads your files

Reading files inside the workspace folder needs no approval: the agent opens a report, spreadsheet or code in place, without uploading it. The folder in the header is the boundary: nothing outside it is reachable.

![The agent reads your files](desktop-companion-local-execution--01-01-agent-reads-files.png)

## Step 2. Approval before editing

Before changing a file the window shows the exact diff: what was and what will be. Click Allow and the change lands in the file on disk.

![Approval before editing](desktop-companion-local-execution--02-02-approval-before-edit.png)

## Step 3. Allow one change

Allow applies only this diff. The next file change stops again and shows its own card.

![Allow one change](desktop-companion-local-execution--03-03-allow-one-change.png)

## Step 4. The change lands in the real file

The edit landed in the real file and the agent got an exact description of the change. An attempt to leave the workspace folder is rejected by the app core and returned to the agent as an error.

**Result demonstration.** The edit is already in the file on disk, and the header still shows only the workspace folder.

**Summary.** The agent works with files in place and only inside the chosen folder.

![The change lands in the real file](desktop-companion-local-execution--04-04-file-changed-on-disk.png)
