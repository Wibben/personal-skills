# Validation and test scripts

A validation script decides pass or fail. Examples: unit tests, integration
tests, regression runs, hardware validation scripts, and scripts that run a
whole test matrix. Read `general.md` and the file for the script's language
first.

## The verdict

- **The exit code is the verdict.** Exit 0 only on pass. Every failure path
  exits non-zero, including a crash, a timeout, and a missing input.
- **No trivial pass.** A test must fail if it did no work.
  - Comparing two empty results passes and proves nothing. Seed the input
    with real data: a trip with priced activities, a buffer with a known
    pattern.
  - When an operation repeats N times, check that it ran N times. A check
    on the final state proves only that the last run worked.
  - A test that skips every case is not a pass. Report it as skipped.
- **Check the evidence, not only the exit code.** Name the value, count, or
  log line that proves the behaviour. Where there is nothing to compare,
  that check *is* the whole proof, and a zero or empty value is a failure.
- **Check that errors are absent too.** Search the output for known error
  messages, assertion failures, and warnings, and fail if any appear.
- **An outer time limit is at least the sum of the inner timeouts that it wraps,**
  plus a margin.
- **Judge the device under test with its own time stamps and counters,**
  not with host timing.
- **An error classifier matches the narrowest signal.** A rule that matches
  too much turns an unrelated error into a fatal one, and stops the run.
- **A stimulus does not race the device's own scheduling.** Post requests
  in the order that the device serves them, or the test fails at random.
- **A test does not measure again what the device under test already records.**
  Read the device's record.
- **A step that the test depends on is an explicit step.** It is not an
  effect of a default.
- **Each variant that the ticket or the plan names has a regression entry.**
  A disabled entry still exists.
- **A test with several steps runs each step,** marks each result, and ends
  with one table of all steps. It marks a step NOT RUN only when it cannot
  restore the state that the step needs.
- **Never write a test of a test.** A known-good case and a known-bad case
  check a validation script. A second script that tests it is not a check.
- **Do not commit the test of a script unless the project keeps such
  tests.** A test that is not committed still decides pass or fail for the
  change that it checks.

## Log lines that scripts read

- **Fix the format of each evidence line** and treat it as an interface. For
  example: `RESULT share_viewer: PASS (trips=3, price_fields=0)`.
- **Change the line and its readers in the same commit.** Before you change a
  log line, search the gate scripts for the old text. A stale pattern fails a
  good run. A pattern that matches nothing passes a bad run.

## Reproducibility

- **Log every input that changes the result**: the seed, the configuration,
  the target, and the build or commit ID.
- **Select variants through configuration or arguments**, through one
  mechanism for the whole suite. Do not invent a new override per test.
- **Reuse the existing test vehicles.** Add a mode or a parameter to an
  existing test before you create a new test directory.
- **Every wait has a timeout**, and a timeout is a failure with a message that
  says what the script was waiting for.

## State

**Restore each hardware or system state that the test changes** in a
`finally` block, also on `KeyboardInterrupt`. A Ctrl-C ends the run as a
failure, never as a pass. For a guard on hardware access, see
`debug-scripts.md`.

## Failures

- **No flake attribution without a serial re-run.** Do not blame
  concurrency, flakiness, or the environment until runs that are serialized
  one at a time show it. "Flaky" ends the investigation. "Unexplained" keeps
  the run.
- **Keep the artifacts of a failed run**: the log, the configuration, and
  the seed. Print their location.
- **The failure message names the check, the expected value, and the actual
  value.**
