# General rules

These rules apply to every change, in every language.

## Before and while coding

These principles lean toward caution over speed. For a trivial change, use
judgement.

- **Think before coding.** State your assumptions. If a simpler approach
  exists, say so, and push back when the request looks wrong.
  - Ask only when the possible readings lead to different work. Otherwise
    pick the obvious reading, say which one, and continue.
  - If something is unclear enough that you cannot pick, stop and name what
    is unclear.
- **Simplicity first.** Write the least code that solves the problem.
  - No features beyond the request, and no configurability that nobody
    asked for.
  - No abstraction for code with one use.
  - If 200 lines could be 50, rewrite it. Ask whether a senior engineer
    would call it overcomplicated.
  - **Derive before you add.** Each new field, parameter, flag, enum, type,
    wrapper, or function answers one question: which existing value could
    this come from? If one exists, do not add the item. A parameter that
    always has one value is a constant. An optional parameter that every
    caller sets is required. A plan that names an item does not prove that
    the item is needed, unless it names the future uses and their sources.
  - **An error path needs a named failure.** Say how the failure can
    happen. An operation that cannot fail gets no wait and no return code.
- **The shape first, then the smallest diff.**
  - Pick the shape first. A boolean flag fits one feature that needs a
    switch. A structure, such as a table of operations, fits when more
    features of the same kind are known to follow. A ticket, the user's
    words, or code that already repeats the shape must say so. A guess
    that they might follow is not enough.
  - Then make the smallest diff that reaches that shape. Remove before you
    add, and design for the callers that exist today.
- **Surgical changes.** Every changed line traces to the request.
  - Do not "improve" nearby code, comments, or formatting, and do not
    refactor what is not broken.
  - Remove the imports, variables, and functions that *your* change left
    unused. Mention other dead code. Do not remove it unless asked.
- **Goal-driven execution.** Turn the task into a check that can pass or
  fail, then work until it passes.
  - "Fix the bug" becomes "write a test that reproduces it, then make it
    pass". "Refactor X" becomes "the tests pass before and after".
  - For a task with several steps, state a short plan with a check for each
    step.

## Fit in

- **Match the code around you.** In an existing file, copy its naming,
  its amount of commenting, its error handling, and its order of
  declarations. In a new file, copy the other files in the same folder. A
  consistent codebase is worth more than any personal preference.
- **If a file is generated, edit its source.** Look for a "generated" or "do
  not edit" header, or a generator that writes the file. Change the template,
  the YAML, or the schema, then run the generator. A hand edit to a generated
  file is lost on the next regeneration.
- **Find how the repository does the task first.** Before you write a
  loop over a bitmask, a register access, a table, a constant, a call
  sequence, or a new function, search for the same task. Search by its
  verb and its noun in the platform layer, in the class that owns the
  data, and in the project's utilities. Use the form, the type, the
  function, or the helper that the repository already has, such as
  read-modify-write macros, a poll helper, or a CSV writer. A different
  name is not proof of a different job. Do not give a second name to a
  value that already has one. A new file is a last resort.
- **Put each new thing where its kind lives.** A check goes in the
  project's validation hook. A symbol with one user stays next to that
  user. A new field, parameter, or configuration key goes next to the
  related ones, in the order of the sibling code. A script goes in the
  project's scripts package or folder, not in a new top-level directory.
  Look for the existing home before you make one.
- **Do not regenerate or convert an artefact that the upstream build already gives.**
  Copy it. Follow the base branch's way unless a reason is written down.
- **Register each new file** in each list that names files: install and
  package lists, CI lists, and format or lint ignore lists.
- **Keep vendored and generated copies in their own folder,** apart from
  hand-written code.
- **Take a licence or copyright header from the written policy.** Do not
  copy it from a nearby file.

## Layers

- **Put code in the lowest layer that owns its concept.** Helpers for the
  hardware go in the platform layer. Facts about a device go in the module
  that owns the device. Code that one or two tests use stays in a test, and
  the other test imports it.
- **Imports go down the layers.** A library does not import a test script,
  a command-line tool, or a debug tool. If two modules need each other,
  move the shared part down. Do not import inside a function to avoid an
  import cycle.
- **A module keeps one purpose.** Put new code in the module that has its
  purpose. A command-line tool does not grow into a library.

## Scope

- **Keep the diff to the task.** Do not edit existing shared configuration
  to make new code work. Code that already works probably depends on that
  configuration. If it must change, propose the change and wait.
- **Fix the cause, not the symptom.** Do not add an ignore-list entry, a
  pragma, or a suppression to make a check pass. Fix the source, so that
  each consumer gets the fix. Do not build a layer of code around one error
  that something swallows: stop the swallow, and use the error that the
  platform already raises. A fix covers each site of the pattern: search
  for the same pattern before you commit, and fix each site, or name it in
  the message. When the code and its doc disagree, find out which one is
  right.
- **Reuse before you invent.** Extend the helper, test, fixture, or script
  that already exists. Add a new parameter, wrapper, or abstraction only
  when extending the existing one cannot do the job.
  - A predicate that you use once or twice stays inline. A clear substring
    test or field read needs no helper function and no module-level set.
  - Do not add a narrow predicate: an `is_<one_case>()` helper that tests
    one case for one caller. Inline the test, or widen the helper to the
    family of cases.
  - Give new constants short names, and put each one next to the related
    constants.
  - **Do not measure again what the system already records.** Read its
    counter or its record.
- **The size of a change matches the size of the request.** A request for a
  one-line change gets a one-line change. Each public field, config option,
  diagnostic, and generated doc that the request does not name needs a
  reason in the message.
- **A refactor shows a net gain, with numbers:** fewer lines, less
  complexity, or fewer dependencies. If it shows none, do not ship it.
- **Move the callers.** Do not keep a compatibility layer for callers in
  the same repository. Name in the message each caller that the change does
  not move.
- **No compatibility branches** in new code for a platform version that
  none of its users run.
- **A class, a layer, or a module needs a job:** more than one user, or
  real state. A class or a module that only forwards to another one, that
  holds one function, or that saves a few lines, goes.
- **A default lives with its consumer.** Do not add a shared constant for a
  path or a value that each consumer already declares as its own default.
  Such a default is not a shared value. A request to remove a constant is a
  removal, not a move.
- **One source of truth for shared values.** If two layers need the same
  constant, derive one from the other. Examples of such layers: firmware and
  host, server and client, schema and code. Parse the header, generate the
  types, or import the module. Do not copy the value by hand, because copies
  drift.

## Names

- **Spell names out.** Do not shorten an object or a config to a one-letter
  alias. Use the full name every time. Loop indices are the exception.
- **Timestamps end in `_timestamp`.** A variable, parameter, or struct field
  that holds a point in time ends in `_timestamp`: `start_timestamp`,
  `next_check_timestamp`. A duration names its unit: `timeout_ms`,
  `elapsed_s`. In a camelCase language, use `startTimestamp` and `timeoutMs`.
- **One concept, one name.** Related modules, tests, and configs use the
  same key name and shape for the same idea. When names differ for no
  reason, a reader cannot tell a real difference from an accident. When two
  names must differ, write down why.
- **A name says the whole job.** A function that checks files, prepares the
  device, loads an image, and checks the result is not `load_image`. Do not
  coin a term that the reader must look up.
- **Group fields by role and level,** not by where they were in the old
  code. A group name says the role.
- **One prefix rule per module.**
- **Sibling functions have the same shape.** When two functions do the same
  kind of job, a change to one checks the other. Two paired fields, such as
  `port0_x` and `port1_x`, are an array.

## Comments and documentation

- **Comments explain why.** The code shows what it does. A comment is
  worth keeping when it gives a reason, a constraint, an invariant, or a
  trap. A change keeps such a comment when the code does not show what it
  says.
- **A comment describes behaviour. It does not record history.** No "this
  used to…", no "the bug was…", and no story of the incident. That belongs in
  the commit message and the issue. State the constraint as a fact about how
  the code works.
  **No measurement from one machine or one test setup, and no ticket ID,**
  in a comment or a log string. A comment does not say that something does
  not exist, or where a value was measured.
- **No comment on a helper that its name and signature already explain.**
- **Size limits.** These are maximums, not targets. A one-line summary and no
  note is the common case. Prose that fills every allowance is how a file
  becomes a quarter comments. The limits:
  - Document a function or method with the language's doc-comment format:
    Doxygen or JSDoc `/** … */`, or a Python docstring. Do not use a plain
    block or a series of `//` lines for it.
  - Summary (`@brief`, or a docstring's first paragraph): at most 5 lines.
    Put the reason in a note (`@note`, or a "Note:" paragraph): at most 5
    lines.
  - **A one-line wrapper gets a one-line summary and no note.**
  - **Document a parameter or the return value only when its name and type do not explain it,**
    in at most 2 lines each. List under `Raises:` only the exceptions that
    the function raises itself. Parameter and return lines do not count
    against any total. A doc comment can be longer than 10 lines because the
    signature is wide, but never because the prose is long.
  - A comment before a type, a class, a schema, a constant, or a SQL table:
    at most 10 lines.
  - A comment inside a function: at most 5 lines.
  - Several line comments in a row (`//`, `#`, `--`) count as one block and
    take the same limits.
  - A file header: one to three lines on the purpose of the file.
  - A database migration file starts with one to three lines on what it
    changes and why.

  If an explanation needs more room, it belongs in the design doc, not in the
  source. `scripts/comment-check.py` of this skill counts the limits of a
  block.
- **Reference docs are generated, never retyped.** A list of tables,
  columns, routes, registers, or commands that sits beside the code drifts
  from it. Generate it from the code, between `BEGIN GENERATED` and
  `END GENERATED` markers, and take the prose from a comment or a doc string
  at the definition. Document a route or a column where you define it, in
  the same edit. Never hand-edit a generated region. If it is wrong, the code
  or its comment is wrong.
- **Decisions stay in the spec or the design doc.** Generated docs say what
  exists. The spec says why it is that way.
- **Documentation stays broad.** A docstring or a README describes behaviour
  and purpose. It does not name private variables, internal helper functions,
  or the steps of the implementation. Those change without notice and the
  doc goes stale.
- **Code and docs change together.** Every change to code updates the
  docstrings, comments, READMEs, and design docs that describe it, in the
  same commit. Every change to docs that describes behaviour checks that the
  code matches.
- **Status lives in one place.** Implementation status (done, stub, not yet
  supported) goes in the plan or the design doc, not in per-symbol comments.
  Status comments go stale without anyone seeing.
- **State a rule once,** at the code that enforces it. Other places link to
  it or say nothing.
- **Do not present a guess as a fact.** A theory about hardware, timing, or
  another system belongs in your message to the reviewer. Do not put it in a
  comment, where later readers will believe it. If you have not seen it
  happen, say so or leave it out.
  **A claim about hardware or another system names its source:** a spec
  section, a register document, the hardware source, or a test. Without a
  source, mark it "assumed" or remove it. Do not use such a claim to justify
  code that is unsafe if the claim is false. A comment that names one case
  of a general rule states the rule.

## Changes that touch more than one place

- **Both halves of a producer and consumer pair move together.** If you
  change where data lands, what sets up a state, or when it happens, first
  find every consumer. A consumer is anything that clears the data, waits on
  it, or checks it. When you remove a helper, check *when* its remaining
  callers run, not only that they exist.
- **Add an interface field together with the code that reads it.** This
  applies to fields in an API, a message, a schema, a file format, or a
  config. An unread field does not prepare for the future. It tells readers
  that the interface does something it does not do.
- **Retire identifiers completely.** Before you commit, search the whole
  repository for each identifier that the change renames or removes: fields,
  macros, functions, config keys, and log strings. Include tests, docs,
  READMEs, scripts, and string-based references such as dynamic dispatch,
  reflection, and search patterns in scripts.
- **Some interfaces are names, not signatures.** These are interfaces:
  config and data files that people open by name, command-line options and
  their defaults, exit codes, and the output lines of a tool that other
  teams run. A refactor keeps them. A change to one needs a line in the
  message and a search of its known users.
- **Do not delete an option or a test case only because no automated run uses it.**
  Check its use in a manual run first.
- **Sibling tools give the same option for the same job.** When one tool
  has an option that its siblings lack, add it to the siblings.
- **Example code follows these rules too.** Example code and pseudocode for
  another team include the published headers, read fields through their
  structs, and call the existing API. Do not retype an address, a struct,
  or a constant.

## Checks and tests

- **Green means every check passes.** Type check, lint, tests, and format
  check, run by one project command (for example `npm run check` or
  `make check`). A git hook runs it before a commit lands. Green is not
  "the tests I touched pass".
- **A rule that a script can check is enforced by a script**, in the check
  command, the pre-commit hook, and CI. Examples: comment limits, line
  width, commit-message format, and secrets. A promise to follow a rule is
  worth less than a check that refuses to pass.
- **Some lint rules carry behaviour, not style.** Treat them as errors.
- **No test reaches an external service.** Pass every outbound dependency
  (an HTTP client, a fetch function, a clock) into the code, so tests can
  stub it. A suite that depends on someone's API is unreliable and
  impolite.
- **Test what would be silently wrong.** Write the test for the bug that
  would ship without anyone seeing it: an inverted rate, an off-by-one in a
  boundary, a unit mismatch.
- **Do not test what the type system already proves.**
- **No new test framework** where the language's built-in runner or the
  project's existing one works.

## Secrets

- **No credential in tracked source.** No API key, token, client secret, or
  password, including in test fixtures. Credentials live in an untracked file
  (`.env`, `*.token`, with mode `600`) that `.gitignore` covers, or in a
  secret store.
- **Local data files stay untracked.** A database, a cache, or a log can hold
  session tokens and password hashes. Add their patterns to `.gitignore`.
