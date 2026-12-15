# Create working memory and lock the bank

**Purpose:** Define what the agent remembers during a conversation and which details to exclude.

**Problems solved:** Disabling automatic capture for one agent still allows other agents and users to edit the bank.

**Result:** Create a bank and set it to read-only for the whole company. You need permission to manage banks.

## Step 1. Create working memory

Open Memory in the studio and select Create working memory. If the option is missing, check where the agent already saves facts. Only one bank can receive automatic updates.

![Create working memory](working-memory-bank--01-create-bank.png)

## Step 2. Note the bank name

The suggested bank name comes from the agent name. Check it and select Publish. The agent can then save facts from conversations.

![Note the bank name](working-memory-bank--02-new-bank.png)

## Step 3. Find the bank in the catalog

When you want to stop changes, open the catalog, select Company and search by name. Check the Connected label, then select Lock bank.

![Find the bank in the catalog](working-memory-bank--03-lock-bank.png)

## Step 4. Check who will be affected

The change affects all agents and editors in the company. To stop updates from this agent alone, select Cancel and turn off automatic capture in the agent’s memory settings.

![Check who will be affected](working-memory-bank--04-confirm-lock.png)

## Step 5. Verify the read-only status

**Result demonstration.** Confirm and reopen Memory. The bank now shows a read-only label.

**Summary.** Existing records remain searchable. To resume updates, allow writing in the catalog. Agents with automatic capture enabled will start saving facts again.

![Verify the read-only status](working-memory-bank--05-locked.png)
