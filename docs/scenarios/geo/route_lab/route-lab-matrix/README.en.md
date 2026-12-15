# Geo: time matrix and optimal order

**Purpose:** Compare distances between several locations in the route matrix.

**Problems solved:** the tools automatically build a duration matrix and a delivery stop sequence.

**Result:** a 2×2 matrix and an optimal two-point order are displayed.

## Step 1. Select the Matrix tool

Select «Matrix» in the toolbar. The map enters point-selection mode for comparing travel times.

![Select the Matrix tool](route-lab-matrix--01-matrix-tool.png)

## Step 2. Add comparison points

Place two points on the map. The compute button becomes available when there is enough data for the matrix.

![Add comparison points](route-lab-matrix--02-matrix-points.png)

## Step 3. 2×2 duration matrix computed by the real engine

Click «Compute». A 2×2 table appears with travel time between each pair of selected points.

![2×2 duration matrix computed by the real engine](route-lab-matrix--03-duration-matrix.png)

## Step 4. Optimal order: sequence S → P2 with route totals

**Result demonstration.** Switch to «Order», place a start and a stop, and compute. The panel shows S → P2 and route totals.

**Summary.** You can now compare travel times and obtain a ready stop sequence.

![Optimal order: sequence S → P2 with route totals](route-lab-matrix--04-optimal-stop-order.png)
