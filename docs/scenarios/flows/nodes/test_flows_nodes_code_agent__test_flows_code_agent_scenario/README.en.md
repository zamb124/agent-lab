# Running your own code in an agent

**Purpose:** Publish a program from its source link and verify the program ID in the log.

**Problems solved:** check the detected language and startup command before building.

**Result:** the build log shows whether the agent image was created.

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

Check the command, select Build image and wait for publication.

![Build the image](test_flows_nodes_code_agent__test_flows_code_agent_scenario--05-build-image.png)

## Step 6. Check the program identifier

The status panel shows the published program identifier.

![Check the program identifier](test_flows_nodes_code_agent__test_flows_code_agent_scenario--06-build-progress-logs.png)

## Step 7. Open the publication log

**Result demonstration.** Compare the program ID in the log with the ID on the publication card.

**Summary.** Matching IDs confirm which version the node will run.

![Open the publication log](test_flows_nodes_code_agent__test_flows_code_agent_scenario--07-build-logs-modal.png)
