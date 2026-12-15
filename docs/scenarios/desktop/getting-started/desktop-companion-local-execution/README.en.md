# Review an edit to a report in your workspace

**Purpose:** Ask the agent to correct a number in a report on your computer.

**Problems solved:** Compare the proposed text with the original and approve just this replacement before it is saved.

**Result:** The value in `documents/отчёт.txt` changed from 12% to 18%.

## Step 1. The agent reads your files

Reading files inside the workspace folder needs no approval: the agent opens a report, spreadsheet or code in place, without uploading it. The folder below the composer is the boundary: nothing outside it is reachable.

![The agent reads your files](desktop-companion-local-execution--01-01-agent-reads-files.png)

## Step 2. Approval before editing

Compare the original and proposed lines. The report should say 18% instead of 12%. Check the filename and both values.

![Approval before editing](desktop-companion-local-execution--02-02-approval-before-edit.png)

## Step 3. Allow one change

Select Allow. This approves only the replacement shown here. You will be asked again for the next edit.

![Allow one change](desktop-companion-local-execution--03-03-allow-one-change.png)

## Step 4. The change lands in the real file

The edit landed in the real file and the agent got an exact description of the change. An attempt to leave the workspace folder is rejected by the app core and returned to the agent as an error.

**Result demonstration.** The edit is already in the file on disk, and the workspace appears below the composer.

**Summary.** The agent works with files in place and only inside the chosen folder.

![The change lands in the real file](desktop-companion-local-execution--04-04-file-changed-on-disk.png)
