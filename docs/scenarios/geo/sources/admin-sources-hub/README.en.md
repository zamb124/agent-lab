# Geo: sources and regions hub

**Purpose:** Find geographic data sources and check their import status.

**Problems solved:** an administrator can see pipeline health, run a source, and keep the region list current.

**Result:** the source is started and a test region is created, edited, and removed from the list.

## Step 1. Sources hub: pipeline, sources, cursors, enrichment, stats and regions

Open «Coverage». Six cards show the pipeline, sources, cursors, enrichment, statistics, and regions.

![Sources hub: pipeline, sources, cursors, enrichment, stats and regions](admin-sources-hub--01-sources-hub.png)

## Step 2. Region editor: name, kind, bbox, extracts

Click add in the regions card. The editor defines the name, type, and bounds of the area covered by the import.

![Region editor: name, kind, bbox, extracts](admin-sources-hub--02-region-editor.png)

## Step 3. Region created and listed

Fill the required fields and save the region. The «e2e-region» row appears in the table and is available for editing.

![Region created and listed](admin-sources-hub--03-region-created.png)

## Step 4. Region edited and removed — list is up to date

**Result demonstration.** Change the region title, save it, then delete it through the confirmation dialog. Its row disappears, so the list contains only current regions again.

**Summary.** You can now monitor sources and fully manage import regions.

![Region edited and removed — list is up to date](admin-sources-hub--04-region-list-updated.png)
