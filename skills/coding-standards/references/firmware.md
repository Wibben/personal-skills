# Firmware and embedded code

Read `general.md` and `c-cpp.md` first. These rules add the constraints of
code that runs without an operating system, or on a small one.

## State

- **No dynamic allocation after initialization.** Size buffers at compile
  time or allocate them once during bring-up.
- **No recursion**, and no large arrays on the stack. Stack size is fixed and
  an overflow corrupts memory without an error.

## Hardware access

- **Access registers through the project's accessors** (read, write, and
  read-modify-write helpers). Do not dereference a raw `volatile` pointer in
  driver logic.
- **Use the register definitions the project already has**, generated or
  from the vendor (for example, CMSIS device headers or Zephyr devicetree
  macros). Do not type an address or an offset by hand, and do not add a
  wrapper macro that only one place uses.
- **Order matters.** Where a write must reach the device before a later
  access, use the barrier or fence the platform requires, and say why in one
  line.
- **Every poll loop has a timeout.** A loop that waits on a hardware bit
  stops after a bounded time or count, and reports which bit it was waiting
  on. Never spin forever.
- **Read-modify-write on a shared register** happens in a critical section,
  or uses the hardware's set and clear registers.
- **Set by name each register field that the behaviour depends on,** also
  when the value is 0.
- **Build a register value from its reset default or from a read.** Change
  only the fields that differ, and write once. Do not keep one write path
  per state.
- **A read-modify-write reads and writes the same instance.** Do not write
  the value that you read from one instance to the others.
- **An encoded register value has a typed enum,** not a plain integer with
  literal values.
- **A state change has a request and a confirmation.** Request it while the
  block can still answer: a block in reset does not acknowledge. Keep the
  wait for the confirmation, also when the code is shorter without it.
- **A cleanup step releases only what its own step acquired.**
- **Read a counter that is wider than one register with the shared reader.**
  The reader follows the latch order and handles the wrap of the low word.
- **Do the initialization that every path needs before the first early return.**

## Interrupts and concurrency

- **Keep interrupt handlers short.** Acknowledge, capture, signal, and
  return. No blocking calls, no logging to a slow device, no polling.
- **Data shared between a handler and the main loop** is `volatile` or
  atomic, and a multi-word update happens with interrupts masked or behind a
  lock.
- **State the owner.** For each shared region, one side writes and the other
  reads, or a written protocol says who owns it when.

## Interfaces with the host

- **State byte order and packing** for every struct that crosses the
  boundary.
- **Reject an out-of-range value from the host, and report it.** Do not
  wrap it into the range.
- **Give a wide field its full-width type, such as `uint64_t`, and a result
  a typed struct.** Do not split a value into words by hand.
- **The firmware does not write a block that the host owns as input.** Put
  results in a result field.
- **A linker script takes shared addresses from the header,** with
  `--defsym` or a `cpp` pass, or checks them with `ASSERT`.

## Diagnostics

- **Log with the project's levels.** The default build prints only errors and
  milestones. A hot path does not log.
- **Counters over prints** for events that repeat. A counter that the host
  can read costs nothing when nobody looks.
- **Do not remind the user to rebuild generated binaries** (`*.bin`,
  `*.hex`, `*.elf`, and similar). The user rebuilds them when they decide
  to.
