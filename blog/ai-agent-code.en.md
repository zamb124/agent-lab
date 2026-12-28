---
title: "Where AI agent code runs and why five lines of Python get a virtual machine"
summary: "One order, two calculations and a packing slip that could reach the wrong customer. We look at how {platformName} runs code, track down a missing file and measure the cost of waiting for a machine."
date: 2026-12-20
updated: 2026-12-28
author: "{platformName} Team"
tags: [ai-agents, flows, sandbox, python, architecture]
cover: cover.png
---

A box holds 12 books. A customer orders 25, so the bookshop assistant works out that the warehouse needs three boxes. A minute later the customer writes, “Take one book off my order.”

Two boxes will do. Same customer, same order, one number has changed. Why would we boot another operating system to work that out?

On one of our test machines it took less than a millisecond to assign a virtual machine that was already running. The answer from a C# program came back 609 milliseconds after we asked for the machine. All that particular program did was add one to a number.

Where did the time go? And how did a file we knew we had packed into the image go missing on another test machine? These are two problems we ran into while testing the Rust version of Sandbox ahead of its release in {platformName}. The measurements below describe those tests.

## What could go wrong in five lines?

The agent editor calls each step of a workflow a node. Here is the entire node that counts boxes.

```python
from math import ceil

def run(args, state):
    books = args["books"]
    return ceil(books / 12)
```

The order details arrive in `args`. The `ceil` function rounds up to the next whole number. The workflow also supplies its current `state`, which we can ignore for now.

Pass in 25 and we get 3. Pass in 24 and we get 2. We could load Python once and call this function all day in the same process.

Now the shop asks for a packing slip. The developer adds a PDF library. A handy method writes the document to a temporary file. The next step picks it up and attaches it to a warehouse task.

Suppose the library always writes to `/tmp/order.pdf`. It creates the first document successfully. On the next order, a character in the customer's surname is missing from the font. The library reports an error. The developer, in a hurry, checks only one thing.

```python
if path.exists():
    return path.read_bytes()
```

The file is there. Whose packing slip is it?

We made up this particular bug. What matters for the design is that the developer can change those five lines at any time. Tomorrow the library might keep its own cache. A week later the developer might replace the script with a compiled program that starts child processes. We have no way of listing everything we'll have to clean up after every program.

We wanted something we could test. The next invocation must have no access to the previous process's memory or temporary files, even if both invocations belong to one company and arrive a second apart.

## Which part of a program can we reuse?

“Program” can mean the files on disk, including the libraries. It can also mean a running process, with its variables and open files.

**We want to reuse the files that make up the program. We want the process and its temporary files to live for one invocation.**

When the developer publishes the function, Sandbox checks the source and builds an image. Think of it as the contents of a disk ready to boot. It contains the program, its runtime and the libraries it needs. The published version gets an identifier called `program_id`.

Flows keeps track of the order, what the buyer said and which step to run next. A language model can interpret “take one book off.” By the time Flows needs to calculate the number of boxes it has an ordinary integer, 24.

| Program version | Books | Machine | Boxes |
| --- | ---: | --- | ---: |
| Same `program_id` | 25 | A | 3 |
| Same `program_id` | 24 | B | 2 |

Flows sends the identifier and the new order details. The source stays where it is. If the program needed a compiler, that work ended at publication.

Sandbox assigns each invocation a separate virtual machine with its own Linux kernel. The program files are read-only. Each invocation has its own temporary directory. The first machine can still be shutting down when the second one starts. The second machine won't see the first one's `order.pdf`.

There is a cost to this design that's easy to miss. Returning the string `/tmp/order.pdf` to the next step is useless. The next step would look for that path on another computer. To keep the packing slip, save it through the platform's file service and pass its identifier to the next step.

## Why put the container in a VM?

An ordinary container can have a private temporary directory too. That would take care of the stray PDF. Why go further?

Agent developers choose their own dependencies. Two ordinary Linux containers can see different directories while sharing the same host kernel. We wanted each independent invocation of user code to have its own kernel.

We kept the container image. The format we use to store it is called OCI. A service called containerd manages images and their layers on the machine that runs the code. A hundred programs can share one copy of the layer that contains the Python interpreter. Kata Containers starts each program in a VM. Cloud Hypervisor creates that VM using KVM, the hardware virtualization facility in Linux.

Separating the image from the machine gave us a useful way to test recovery. We sent three simultaneous requests to publish the same project. During the build, the program wrote the Linux boot identifier into a file. This identifier changes every time the operating system starts.

All three requests returned the same `program_id`. We ran the program and read the build machine's identifier. Then we waited for the execution machines to drain and removed the local copy of the image from the node. We left the original in the platform's publication store.

What should happen on the next invocation? A quiet rebuild would have looked convincing. The code would have run and the file would have existed. But it would have contained a different number.

The number matched. The trace showed one build and two executions. In a separate test we read the boot identifier inside each execution machine and got three different values in three invocations. **We were looking for identical identifiers in the build test and different ones in the execution test.**

## How do libraries get into a machine with no internet access?

Python includes `math`. For the PDF library, we need to know where to get it and how to retrieve the same version with all its dependencies a month later.

A Python project can include a `uv.lock` file that records package versions and archive details. For individual dependencies the developer can also specify a direct URL from a supported registry, the size and a checksum in `sandbox.toml`.

Sandbox fetches and verifies the archives at publication. When a package needs installation, the installer runs inside a separate build VM. The developer specifies which build outputs belong in the final image. The program can run from that image even when the package registry is down.

There are limits. A library might require a missing system package or ship a binary for a different processor. Some libraries download fonts or models on first use. The execution VM has no direct internet connection. The developer has to include those files in the image or retrieve them through a permitted platform tool.

## Who tells the warehouse?

The assistant can recalculate the number of boxes as often as the customer changes the order. Creating a warehouse task on each change would leave the packing team with two tickets, one asking for three boxes and the other for two.

In our example the assistant first shows the customer the calculation. Once the buyer confirms the order, Flows calls `work_item_create`. The service that stores tasks in {platformName} is called Worktracker.

| Caller | What the Sandbox gateway checks | Who saves the task |
| --- | --- | --- |
| A step in Flows | Signed execution context and tool permission | Worktracker |
| Code in a VM | Signed execution context and tool permission | Worktracker |

The gateway verifies who started the program and which actions it may request. Worktracker applies its own access rules. Saving the task doesn't require a second VM.

The temporary file disappears when the VM shuts down. The task survives because another service recorded it. If the response gets lost, a timeout alone can't tell us whether the warehouse received the order. Repeating the call could create a duplicate.

The shop needs a way to associate the order with the warehouse task and check what happened to the first request before retrying. Machine isolation solves the stray file problem. It can't keep the warehouse from getting two tickets for one shipment.

## A missing file that was right there on disk

On our first run on a Linux x86-64 test instance, Python never got control. The guest reported it couldn't find `/src/.linnex-shim`. That's the small program that accepts input, starts user code and returns the result.

Had we left it out of the image? We checked the unpacked layer. The file was there. It was even executable. We started working our way back up the directory tree.

An `x` in Linux permissions has two meanings here. On a file it lets you execute it. On a directory it lets you pass through. Permission to execute a file is of little use if you can't reach it.

We ran `namei -l`, which shows permissions for each part of a path. Here are the last three components in two runs of the same image.

```text
                     Failure       Success
fs                   drwx------    drwxr-xr-x
  src                drwxr-xr-x    drwxr-xr-x
    .linnex-shim     -rwxr-xr-x    -rwxr-xr-x
```

The directory called `fs` becomes the root of the program's file system. It belonged to the system administrator. That's whose privileges we had when we looked for the file. The program inside the VM runs as an ordinary user.

We could reproduce the failure. We had restricted access to new files and directories on the test rig with a Linux setting called `umask`. A value of `077` leaves access to the owner alone. The process that unpacked the image inherited the setting.

We kept the test workspace private and gave just containerd a `umask` of `022`. Other users could now pass through the root directory. Only its owner could change its contents. With `077` the error came back. With `022` the program ran again. The image checksum stayed the same throughout.

## What fits into 50 milliseconds?

The cheapest way to handle the second order would be to keep Python alive after the first call. We would also keep everything we set out to discard, including the first customer's packing slip.

Instead, once a machine is assigned, the service can start preparing another one. It belongs to a particular company and program version but has never received an order. We call this a warm machine. Only unused machines can wait in the pool.

Remember the 609 milliseconds at the beginning? Assigning a warm machine took 0.72 ms. The .NET runtime was already running. The loader opened the user's compiled code after the input arrived. It then had to call the function and send the result back. The clock stopped at 609.33 ms.

How much of that went into loading the code? We can't tell from those two timestamps. We do know that nearly all the elapsed time came **after** assignment. Making the pool bigger is unlikely to save us those 609 milliseconds.

| Language | Median time to result on a warm VM |
| --- | ---: |
| TypeScript | 52.08 ms |
| JavaScript | 88.52 ms |
| Python | 154.29 ms |
| Go | 419.96 ms |
| C# | 614.52 ms |

This separate series ran on Linux ARM64. Each program added one to a number. We ran each language three times and took the middle of the three measurements. All 15 machines were ready in advance. The fastest call took 50.74 ms. In another ten calls, three finished within 50 ms. Can we promise that for every invocation? It's too early. These measurements exclude model inference, the request from Flows and the time it takes to prepare the next machine.

## What changed on the server?

We repeated the experiment on a Linux x86-64 server. The server could run two test VMs at a time, with one virtual CPU each. The function still added one to a number.

We started with ten calls per language. One of the fifty missed the deadline. A C# call took 53.46 ms. In a later run, all fifty finished in time. Had we fixed the delay?

We increased the sample to 1,000 calls, 200 per language. Before each request we waited for a fresh machine to finish booting. We started the timer when the worker requested a ready machine and stopped it when the result came back.

All times are in milliseconds. To find p95, we sorted the 200 calls from fastest to slowest and took the 190th. At least 95% of calls finished within that time. We measured setup separately. Median setup time ranged from 1.57 seconds for Go to 2.43 seconds for Python.

| Language | Median | p95 | Maximum |
| :--- | ---: | ---: | ---: |
| Python | 5.33 | 8.48 | 12.27 |
| JavaScript | 5.99 | 8.54 | 12.23 |
| TypeScript | 6.25 | 9.36 | 14.19 |
| Go | 19.26 | 24.06 | 37.08 |
| C# | 40.34 | 46.07 | 130.49 |

**All 1,000 answers were correct. We received 995 within 50 ms.** All five delays came from C#. The slowest call took 130.49 ms. Assigning the machine took 0.37 ms. The rest of the time elapsed between assignment and the response. To tell how much went into loading the code, we need timestamps inside the guest.

## What did C# do before the first order?

Before declaring the machine ready, our C# launcher would write an empty dictionary to JSON and read it back. What came in with the first order? A number, for a start. The reply also carried a status string and a flag indicating whether the function returned the state itself. By the time .NET first handled some of those types, a customer was waiting.

We gave the launcher a sample that looked more like a real reply. It now writes and reads the sample and opens the input and output streams before it signals readiness. The bookstore code still waits for an order.

We repeated the thousand calls. The C# p95 dropped from 46.07 to **18.52 ms**. Median preparation time rose slightly, from 2.03 to 2.07 seconds. Two calls took more than 50 ms, one in C# (55.12 ms) and one in Go (80.90 ms).

Back at the bookstore, a calculation like this one in Python would take about five milliseconds for the first customer. Preparing the next machine takes almost two and a half seconds. What happens if eight more customers arrive in that time?

## Eight customers at once

Prewarming can hide most of the startup cost on a chart of the first request. A queue makes that cost visible again.

In a separate experiment on the same two-slot server, we used a prebuilt Python program that parsed a version number and returned a result along with a few facts about the machine. We turned off prewarming.

We issued 16 requests per round. We started with a single client waiting for each response before issuing the next request. In the last round eight clients did the same thing concurrently.

All times are in milliseconds. Before assignment, a request waits for a free slot and for Linux to boot. After assignment, the worker sends the input and waits for the result.

| Clients | Before assignment | After assignment | Total |
| ---: | ---: | ---: | ---: |
| 1 | 1,467 | 486 | 1,960 |
| 2 | 2,114 | 597 | 2,712 |
| 4 | 4,795 | 619 | 5,418 |
| 8 | 10,439 | 618 | 11,071 |

Each column has its own median. The middle values can come from different requests, so adding the first two timings won't necessarily give the third.

Look at the last two rows. Doubling the number of clients barely changed the time after assignment. The wait before assignment grew by over five seconds. Each client needed a free slot. Even after the program had sent its answer, the slot remained occupied until cleanup finished.

All 64 calls returned the expected results. We saw 64 distinct Linux boot identifiers. The slowest call took 12.44 seconds. That's a useful isolation test. Twelve seconds is a long wait for a customer who took a single book off an order.

We changed the program and turned off prewarming, so we cannot compare those seconds directly with the previous table. But why does even a single customer wait almost two seconds?

## Where the first second goes

We repeated 16 runs with one client and recorded events from containerd. This service receives the controller’s request to create a container and reports when the process is ready to start.

The median gap between creating the container record and having a task ready to start was **1,539 ms**. Kata boots the virtual machine during this interval. Starting the process took another five milliseconds. Even instantaneous delivery from Flows would leave us over a second on a cold start.

We also found a mistake in our measurements. We had given the test environment a budget of two CPU cores and 4 GiB of memory. When we checked the Linux process groups, we found that the controller was subject to this limit. The machines themselves were in a different group.

The tables above tell us how many machines ran at once. We cannot use them to estimate the full cost of the server. The controller and its machines now share a parent group. Before sending the order, the controller checks that the group for that particular machine has running processes.

## What survived the first order?

The buyer confirms 24 books. The function returns 2. Flows can show the result while the VM shuts down. The warehouse gets a single ticket asking for two boxes.

When the buyer reopens the conversation tomorrow, the assistant will need the order number, the agreed quantity and the warehouse ticket number. We deliberately kept all three outside the VM. Nobody has to remember to delete that temporary file.

To try the calculation in Flows, [add a code step](/documentation/en/scenarios/flows/process-with-code/). Run it with 25 books and then with 24. Check that the next step receives three boxes on the first run and two on the second.
