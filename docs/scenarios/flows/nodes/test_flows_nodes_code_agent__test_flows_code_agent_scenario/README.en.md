# Running your own code in an agent

How to bring agent code from GitHub or an archive, confirm language auto-detection, and build the runtime image.

## Step 1. Paste the code link

Paste a GitHub repository URL or a direct zip archive link into the code link field. You can also drag files or a folder into the dashed zone below.

![Paste the code link](test_flows_nodes_code_agent__test_flows_code_agent_scenario--01-source-url-empty.png)

## Step 2. Click Import

The platform downloads the code and shows its file tree. Even if you pasted a link to a branch or commit, the version is resolved automatically.

![Click Import](test_flows_nodes_code_agent__test_flows_code_agent_scenario--02-import-click.png)

## Step 3. Review auto-detection

The platform detected the language and run command from project files. You can see the evidence — which files it found. If the command does not fit, you can edit it below.

![Review auto-detection](test_flows_nodes_code_agent__test_flows_code_agent_scenario--03-detection-card.png)

## Step 4. Apply the settings

The Apply button copies the detected language and command into the node settings. The command is written as plain terminal text — for example: python main.py.

![Apply the settings](test_flows_nodes_code_agent__test_flows_code_agent_scenario--04-detection-applied.png)

## Step 5. Build the image

Click Build image — the platform packages the code with all dependencies into an isolated image. The first build takes a few minutes, rebuilds take seconds thanks to dependency caching. Progress is shown in the status line above the button — you can close the editor, the build continues in the background.

![Build the image](test_flows_nodes_code_agent__test_flows_code_agent_scenario--05-build-image.png)

## Step 6. Follow the build in realtime

While the build runs, the status card shows a live log tail — you can see which step is executing right now. The Open logs button unfolds the full realtime build log. If anything goes wrong, the error is visible right in the log.

![Follow the build in realtime](test_flows_nodes_code_agent__test_flows_code_agent_scenario--06-build-progress-logs.png)

## Step 7. Full build log — Open logs button

The Open logs button unfolds the full build log: every docker build step with timestamps. While the window is open, the log keeps filling in realtime — no refresh needed. This log always shows which step the build is on and how it ended.

![Full build log — Open logs button](test_flows_nodes_code_agent__test_flows_code_agent_scenario--07-build-logs-modal.png)
