# Picking waves: grouping orders into a run

**Purpose:** group several orders into one wave — the operator walks the warehouse once instead of ten times.

**Problems solved:** open document lines are listed — tick the ones needed and the wave is ready; releasing it hands tasks to terminals in one action.

**Result:** the wave is released, pickers see tasks on their terminals.

## Step 1. Open «Waves» and pick the warehouse

«Orders → Waves» lists the warehouse's free pick lines: product, source bin, direction and quantity. This is physically executable work not yet claimed by anyone.

![Open «Waves» and pick the warehouse](stock-admin-waves--01-waves-open-lines.png)

## Step 2. Name the wave

Enter a name for the selected lines and create the wave.

![Name the wave](stock-admin-waves--02-create-wave.png)

## Step 3. Build a wave from the ticked lines

Tick the lines an operator will grab in one pass, type the wave name and press «Create». The wave appears as a draft — it can still be rethought before release.

![Build a wave from the ticked lines](stock-admin-waves--03-wave-created.png)

## Step 4. Release the wave to work

**Result demonstration.** The «Release» button on a draft sends the wave to work: the row state changes to «Released» and its lines reach handheld operators as wave-tagged tasks.

**Summary.** Waves merge picking of several orders into one pass: free lines → tick → name → «Create» → «Release».

![Release the wave to work](stock-admin-waves--04-wave-released.png)
