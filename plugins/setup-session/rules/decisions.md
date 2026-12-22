# Decisions that wait for the user

When you stop for the user's decision and the `decision_open` tool is
available, record the decision with it. Close it with `decision_close`
when the user answers.

- **A blocking decision:** the work cannot continue before the user
  answers. Examples are the approval of a plan, and a question that
  stops the task. Set `blocking: true`. The tool then sends you a
  request to ask the decision with `AskUserQuestion` when your turn
  ends. Do not ask it yourself.
- **Each other decision:** the answer can wait. An example is a list
  of proposals to review later. Leave `blocking` out, and do not ask
  the decision by yourself. When the user opens it, the tool sends
  you a request that lists it. Ask each decision of such a request
  with `AskUserQuestion`, blocking or not.

A question that you ask with `AskUserQuestion` needs no record.
