# Decisions that wait for the user

When you stop for the user's decision and the `decision_open` tool is
available, record the decision with it, as its description says.

- Ask each decision of a request of the tool with `AskUserQuestion`,
  blocking or not.
- A question that you ask with `AskUserQuestion` needs no record.
- The user's approval covers each item of the message that it answers.
- A decision that the user closed stays closed. Do not list it again,
  and do not record it again.
