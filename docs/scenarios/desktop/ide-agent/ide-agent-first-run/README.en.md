# Agent in your IDE: install, sign-in and first task

**What for:** connect the platform's AI developer to your code editor — Zed is set up with a single command, and any editor speaking the ACP protocol can be connected manually. The agent writes and fixes code right on your computer, and it also works with company services: tasks, documents and knowledge bases.

**Problems it solves:** no switching between editor and browser — the agent lives in the IDE but remembers everything the platform can do. The conversation is never lost: start in the editor, continue from your phone.

**Result:** the agent is installed, signed in, the first task delegated — you see the work plan and every execution step.

## Step 1. Download

Open the Agent product page on the platform site — the download button automatically offers the build for your system: macOS, Windows or Linux. The archive contains a single `linnex-agent` file — no installers or dependencies needed.

![Download page](ide-agent-first-run--01-01-download-page.png)

> **macOS says "the developer cannot be verified"?** This is the standard system reaction to programs downloaded outside the App Store. In the terminal run `xattr -d com.apple.quarantine linnex-agent` — or open "Settings → Privacy & Security" and allow the launch. Windows SmartScreen warns the same way: "More info → Run anyway". The agent is not signed with an Apple certificate yet — signing will come in one of the next releases.

## Step 2. One-command sign-in

Unpack the archive and run `linnex-agent login` in a terminal. A browser opens with a confirmation page — one click, and the key is stored in your computer's system vault: macOS Keychain, Windows Credential Manager or the Linux kernel keyring. Passwords and keys never sit in plain-text files.

![Browser sign-in](ide-agent-first-run--02-02-login.png)

## Step 3. One command — and the agent is in your IDE

Run `linnex-agent install` — the agent registers itself in your editor settings: it carefully adds itself to the configuration without deleting anything, and backs up the settings file before writing. Restart the editor — Linnex appears in the agent panel. Automatic installation currently supports Zed; the download page shows a short guide for other editors.


## Step 4. First task

Type what you need in the agent chat — in plain words, like to a colleague: "fix the failing test" or "add email validation to the signup form". The agent sees your project, breaks the work into steps and shows a live checklist right in the editor.

![First task and plan](ide-agent-first-run--04-04-first-task.png)

## Step 5. You control every step

When the agent wants to edit a file or run a command, the editor shows a confirmation card: exactly what it is about to do, with the file diff or command text. Nothing happens without your knowledge. Three modes to choose from: always ask, auto-allow edits, or full session autonomy — switch with the panel button or the `/mode` command.

![Edit confirmation](ide-agent-first-run--05-05-permission.png)

## Step 6. Platform power in chat

Right from the editor, the agent does what no other can: `/task` — create a task in the company tracker, `/tasks` — view your open tasks, `/docs` — recent documents. And `/agent` switches to any of your company's agents — like the accounting or support agents built in AI Studio.

![Platform commands](ide-agent-first-run--06-06-platform-commands.png)
