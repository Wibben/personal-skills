# The feedback loop

A feedback loop is one command that fails on this bug, and that can pass
after the fix. Bisection, hypotheses, and probes all read its verdict.
Without a loop, each of them is a guess. So spend most of your effort here.

A good loop has four properties:

- **It fails on this bug.** It runs the faulty path and checks the exact
  symptom that the user reported. "It did not crash" is not a check.
- **It gives the same verdict on each run.** For a flaky bug, it gives a
  known failure rate that is high enough to read.
- **It is fast.** One run takes seconds, not minutes.
- **It runs with no person.** You start it, and it gives the verdict.

Run the loop at least once before you write the first hypothesis. Record
the command, its output, the failure rate, and the time of one run in
"Reproduction" of the debug plan.

## Ways to build a loop

Try them in this order. Use the first one that reaches the bug:

1. A test that fails, at the level that reaches the bug: unit,
   integration, or end to end.
2. A script that sends a request to a service that runs.
3. A command-line run with a fixed input, and a comparison with a
   known-good output.
4. A browser script that checks the page, the console, or the network.
5. A replay of a captured request, payload, or event log. Save it to a
   file, and send it through the faulty path alone.
6. A small harness that calls the faulty path with one call. It starts
   only the parts that the path needs.
7. A loop of random inputs, for a result that is wrong only sometimes.
8. A check script for `git bisect run`, when a known-good version exists.
9. A run of the old and the new version on the same input, and a
   comparison of the outputs. Two configurations work the same way.
10. A run on a simulator or a board, with a check of the log.
11. Last, a script that tells a person each step and captures the output.
    The person does only the step that a script cannot do.

## Make the loop better

When you have a loop, improve it before you use it:

- **Make it faster.** Cache the setup, skip the parts that the bug does
  not use, and run fewer tests.
- **Make it check the exact symptom.** Compare the wrong value or the
  error text, not only the exit status.
- **Make it give the same verdict.** Fix the time, the random seed, the
  files, and the network.

A slow loop that is flaky gives little more than no loop. A loop that
runs in two seconds with the same verdict each time finds the cause fast.

## A flaky bug

You do not need a clean reproduction. You need a failure rate that an
experiment can read. A failure rate of 1 in 2 gives a clear result in a
few runs. A failure rate of 1 in 100 does not.

To raise the failure rate, try these changes:

- Repeat the trigger many times in one run.
- Run copies of the trigger in parallel.
- Add load to the machine or to the service.
- Add delays at the points where the timing can change.

Record the failure rate before and after each change.

## No loop

When you cannot build a loop, stop and say so. Write each way that you
tried, and why it did not work. Then ask the user for one of these:

- access to the environment that fails
- a captured log, request, or event log of the failure
- permission to add temporary instrumentation to the environment that
  fails

Write no hypothesis before the loop fails. A theory from the code alone
is the guess that this file prevents.
