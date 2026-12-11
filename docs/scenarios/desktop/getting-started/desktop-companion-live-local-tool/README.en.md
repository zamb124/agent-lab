# Live dialogue: the agent reads a file from your computer

**Purpose:** show the path “chat message → local tool → real file → agent answer” without uploading the file.

**Problems solved:** you write in the familiar chat while execution happens on your computer inside the chosen folder.

**Result:** the feed shows the local tool with the file name and the agent answers from the real contents.

## Step 1. Workspace agent

In the catalog find the agent allowed to use the workspace folder. Search by name leaves only the matching cards.

![Workspace agent](desktop-companion-live-local-tool--01-01-workspace-agent.png)

## Step 2. Question about a local file

Write an ordinary request in the chat and name a path inside the workspace folder. There is nothing to upload: the agent asks the app to read the file on your computer.

![Question about a local file](desktop-companion-live-local-tool--02-02-file-question.png)

## Step 3. Live local tool chip

The agent called `local_read`; the app executed it on the computer and returned the real file contents. Such actions stand out in the feed: device icon, tool verb and the path inside the workspace folder.

![Live local tool chip](desktop-companion-live-local-tool--03-03-live-local-tool-chip.png)

## Step 4. Answer from the real file

The result returned to the same platform session by itself and the agent continued its answer with the file contents — nothing to copy or upload.

**Result demonstration.** The feed shows the local file read and the agent answer based on its contents.

**Summary.** You write in the chat while file work happens on your computer.

![Answer from the real file](desktop-companion-live-local-tool--04-04-live-final-answer.png)
