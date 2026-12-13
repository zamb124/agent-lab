# Add an answer self-review

**What for:** this guide blocks giving the customer an answer that failed quality checks.

**Problems it solves:** the agent sometimes replies too vaguely — you need a self-review step before sending text.

**Result:** a reflection review node is wired after the main agent.

## Step 1. Open the agent graph

Open the agent in the editor and find its graph on the canvas. This view shows the order in which blocks process a reply before it reaches the customer.

![Open the agent graph](add-answer-review--01-review-flow-opened.png)

## Step 2. Open the graph with an answer review node

On the canvas a Review (reflection) node sits after the agent, connected by an edge. The reply is checked before it reaches the customer.

![Open the graph with an answer review node](add-answer-review--02-reflection-node-on-canvas.png)

## Step 3. Configure review criteria

Open the review node properties: the critic policy block sets minimum confidence and criteria that block the reply when quality is too low.

![Configure review criteria](add-answer-review--03-reflection-policy-visible.png)

## Step 4. Publish the graph with review

**Result demonstration.** The self-review node is saved in the graph — weak answers can be rejected before reaching the customer.

**Summary.** You can wire a reflection node and configure answer quality control.

![Publish the graph with review](add-answer-review--04-reflection-published.png)
