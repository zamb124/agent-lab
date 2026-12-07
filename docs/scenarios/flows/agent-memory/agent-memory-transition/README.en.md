# From agent to its memory in one click

**Purpose:** quickly see what the agent remembered — without knowing platform internals. Agent memory lives in NetWorkle as an ordinary records space.

**Problems solved:** previously, viewing agent memory required knowing where it lives. Now the transition is a single link right in the agent's memory settings, and the bank itself is created automatically on the first visit.

**Result:** from the agent editor you reach the memory feed in one click — everything the agent remembered is visible.

## Step 1. Open the agent in the editor

Open your agent in the editor. On the left is the block palette: the Agent memory resource lives there too. Memory is not a separate system but an ordinary NetWorkle records space.

![Open the agent in the editor](agent-memory-transition--01-editor-opened.png)

## Step 2. Add Agent memory from the palette

Drag Agent memory from the palette onto the canvas. The memory card opens on the right: a single field — the bank name. Start typing and you will see suggestions with all company memory banks: pick an existing one in one click.

![Add Agent memory from the palette](agent-memory-transition--02-memory-resource-added.png)

## Step 3. Pick a bank from suggestions or type a new name

Pick an existing bank from suggestions — or simply type a new name: the bank does not need manual creation. Once the name is filled in, the Open memory in NetWorkle link appears.

![Pick a bank from suggestions or type a new name](agent-memory-transition--03-memory-bank-chosen.png)

Below the name live the memory settings — all with sensible defaults, so you can simply leave them alone. If you want finer control:

- **Memory depth** — how widely the agent searches the bank. “Narrow” is fast and cheap; “Deep” searches broader and walks relations between records: it finds more but spends more tokens.
- **Memory size in context** — how much room memories may take in the agent’s head per reply. More means better recall, but each reply costs more.
- **Forget older than, days** — when filled in, the agent recalls only fresh records. Handy when old facts no longer matter. Empty means it remembers everything.
- **Remember conversations** — turn off if the agent must not grow memory by itself (for example, you curate memory by hand).
- **Show sources** — the agent receives memory together with citations of the source records: answers are more precise and easy to verify.


## Step 4. Agent memory opened in NetWorkle

You have landed in the memory feed — ordinary NetWorkle graph records. Everything the agent remembered is here: facts about people, agreements, preferences. If the bank did not exist yet, it was created automatically at the moment of the click. Any record can be found with the search above.

![Agent memory opened in NetWorkle](agent-memory-transition--04-memory-feed-opened.png)
