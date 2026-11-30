# Linnex Desktop first run: sign in, workspace and agent picker

**Purpose:** connect the desktop companion to your company, choose the folder the agent may work with, and open the agent chat.

**Problems solved:** the agent sees nothing outside the chosen folder — you control the access boundary from the first launch; sign-in goes through the browser, no password is stored in the app.

**Result:** the companion is authorized, the workspace folder is selected, and the agent chat is ready.

## Step 1. Sign-in screen

After installation the Linnex icon lives in the system tray. The first launch opens the sign-in window: no password is stored in the app — click «Sign in via browser», confirm on the platform page, and the browser returns you to the companion automatically via a linnex:// link.

![Sign-in screen](desktop-companion-first-run--01-01-login-screen.png)

## Step 2. Workspace folder prompt

Right after sign-in the companion asks for a workspace folder. This is the security boundary: the agent reads and modifies files only inside it, and escaping the boundary is blocked in the app core, not by convention.

![Workspace folder prompt](desktop-companion-first-run--02-02-workspace-picker.png)

## Step 3. Lara ready instantly

Nothing else to configure: the companion opens a chat with Lara — the platform's primary agent — right away. She already works with both company services (tasks, documents, mail, CRM) and the files in your workspace folder. Just write what you need done. The companion chat is the very same platform component with zero copies: same feed, files, voice and approval cards. When the agent wants to run a command or modify a file, the companion shows an approval card with a diff — nothing happens without your consent.

![Lara ready instantly](desktop-companion-first-run--03-03-lara-chat-ready.png)

## Step 4. Switching agents

Want a different agent? The Agents button above the chat opens the catalog: every company agent you have access to — the same list as in the web platform. Any agent you create in the flows editor can run here: it gets both corporate services and your workspace folder. The search box filters by name and description. The companion remembers your last choice — the next launch opens your agent.

**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.

**Summary.** You can repeat the route and verify its result in the interface.

![Switching agents](desktop-companion-first-run--04-04-agent-picker.png)
