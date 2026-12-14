# Connect a public memory bank to an agent

**Purpose:** Give an HR assistant access to a reference collection with official sources.

**Problems solved:** Search by topic when you do not know a bank’s name. Conversations cannot change public material.

**Result:** Connect the Russian labour law bank and verify the link it returns.

## Step 1. Open the Memory tab

In the agent studio, select Memory next to Model. On the canvas, open the agent node settings to find the same section.

![Open the Memory tab](connect-memory-bank--01-memory-tab.png)

## Step 2. Choose an existing bank

Select Choose banks from catalog. You can also create working memory later if the agent needs to save facts from conversations.

![Choose an existing bank](connect-memory-bank--02-choose-catalog.png)

## Step 3. Find a reference by topic

Select Public and enter «заработок» (earnings). Check the description, publisher and edition, then select Connect. If the bank is missing, choose Show all and try another word.

![Find a reference by topic](connect-memory-bank--03-search-public.png)

## Step 4. Save the connection

Repeat the search to add more banks. Collapse the catalog and check for the read-only label on the Russian labour law bank. Select Publish.

![Save the connection](connect-memory-bank--04-save-bank.png)

## Step 5. Test the bank

Open Settings and test on the bank card. Leave the edition blank to use the latest release at the start of each conversation. Enter «средний заработок» (average earnings) and select Check.

![Test the bank](connect-memory-bank--05-test-query.png)

## Step 6. Check the original publication

**Result demonstration.** The result lists Resolution No. 540. Select Open source to check the date and number on the official portal.

**Summary.** Your agent has access to the reference bank. You tested retrieval without sending a chat message.

![Check the original publication](connect-memory-bank--06-official-source.png)
