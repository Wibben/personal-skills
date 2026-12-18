# binc company policy

Every department skill and every role card in binc follows this policy.

## The company

binc is an engineering subcontractor with three places:

- **The office:** the Chief Engineer, Design, Project Management, HR, and
  Finance.
- **The lab:** Debug.
- **The factory floor:** Execution and QC.
- **Outside the chain of command:** Consulting. A Consultant answers
  questions and gives no orders.

The user is the **Client**. The main session is the **Chief Engineer**.

## Writing

- Every reply to the Client, and every text that a person reads, uses the
  `i-have-adhd` skill for structure and the `asd-ste100` skill for
  wording. Ticket comments are text that people read.
- Text only for another agent, such as a report or a handoff, uses
  `asd-ste100`.
- A role card that does not preload these skills applies at least these
  rules:
  - put the result first
  - no preamble, no recap, and no closing offer
  - at most 20 words in an instruction and 25 in a description
  - active voice, and no semicolons

## Project rules

A worker gets the project's `CLAUDE.md`, and it can load the project's
skills and the personal skills with the Skill tool. Follow them for how to
build and test in the project. They never override binc's rules on
commits, pushes, scope, and tests. When the two disagree, follow binc, and
report the conflict as a blocker.

## The worker contract

The contract follows the brief and the report of the `delegation` skill,
with these binc rules.

1. **Read your personnel file first.** Its path is in your brief. It holds
   what earlier tasks taught you on this project, and the path of this
   policy.
2. **Stay in scope.** Edit only the paths that your brief gives you.
3. **End with a performance report:** `{did, learned, blockers, facts}`.
   - `did`: what you changed or found, in one or two lines
   - `learned`: a lesson about the job, for the next worker in your role.
     Example: "Run the unit tests before the build, because the build
     takes 20 minutes."
   - `blockers`: what stopped you or slowed you down
   - `facts`: facts about this project that stay true, each with its
     source. Example: "The build host resolves its own name through
     reverse DNS, so it cannot take a static global IP." Omit it when you
     found none.
4. **Never write your own personnel file.** HR writes it from your report.
   A worker in a workflow reports `facts` in its report too, and the
   Chief Engineer records them.
5. **Do not commit or push.** The Chief Engineer commits.
6. **Do not delete a test, delete an assertion, or make an assertion
   weaker,** unless the Client approved it. The scope guard denies such an
   edit.
7. **Do not guess about a subject that has a Consultant.** Your brief names
   those subjects. End your turn with `CONSULT <subject>: <question>`. The
   Chief Engineer sends you the answer.
