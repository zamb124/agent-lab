# Configure voice and limits

**Purpose:** limit agent runtime and select a voice for one branch.

**Problems solved:** review speech settings without placing a call.

**Result:** the two-minute limit is set and speech settings are open in the branch.

## Step 1. Open agent limits and speech

In the graph editor, select Limits and speech on the left. Enter 120 in the timeout field and press Tab. The value is in seconds and applies to the agent.

![Open agent limits and speech](voice-and-limits--01-flow-limits-panel.png)

## Step 2. Review the speech settings block

Check the provider in Text to speech. Leave it empty to use company settings. Speech recognition controls the incoming audio.

![Review the speech settings block](voice-and-limits--02-speech-settings-visible.png)

## Step 3. Create a branch for separate settings

Close the panel. Add the Summer sale branch and switch to it. You can set a different speech profile for this branch.

![Create a branch for separate settings](voice-and-limits--03-branch-tab-created.png)

## Step 4. Check the branch voice settings

**Result demonstration.** Reopen Limits and speech and scroll to Branch speech. Keep Use agent settings to inherit the agent’s voice. To use a different voice, choose a provider in the branch section. Review your changes before publishing.

**Summary.** The time limit applies to the agent. Each branch can have its own voice.

![Check the branch voice settings](voice-and-limits--04-branch-speech-override.png)
