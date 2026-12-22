// The pure helpers of circle-back: ids, store keys, the checks of a
// decision, the texts of the pane, and the fit of the band. No helper here
// calls the engine.

import type { BandLines, Decision, DecisionOption } from '../types'

/** What `decision_open` takes from the model's input. */
type Draft = Pick<Decision, 'title' | 'question' | 'context' | 'options' | 'recommendation' | 'blocking'>

/** The longest title that the pane shows. */
export const TITLE_CHARS = 40

/** The fields of a JSON object, or none for any other value. */
function fieldsOf(value: unknown): Readonly<Record<string, unknown>> {
  return typeof value === 'object' && value !== null ? { ...value } : {}
}

/** The store key of the tool decision `id`. */
export function storeKey(id: string): string {
  return `decision:${id}`
}

/**
 * Makes a decision id from the clock time. Each `attempt` after the first
 * gives another id for the same time.
 *
 * @param now the clock time, in milliseconds
 */
export function newId(prefix: string, now: number, attempt: number): string {
  return `${prefix}${now.toString(36)}${attempt === 0 ? '' : attempt}`
}

/** Whether a stored value is a decision of the current shape. */
export function isDecision(value: unknown): value is Decision {
  const { v, id, title, question, project } = fieldsOf(value)

  return (
    v === 1 &&
    typeof id === 'string' &&
    typeof title === 'string' &&
    typeof question === 'string' &&
    typeof project === 'string'
  )
}

/** The option that `value` holds, as a list of zero or one option. */
function parseOption(value: unknown): DecisionOption[] {
  const { label, description } = fieldsOf(value)

  if (typeof label !== 'string') {
    return []
  }

  return [typeof description === 'string' ? { label, description } : { label }]
}

/**
 * Reads the input of `decision_open`. Cuts the title to the length that the
 * pane shows, and drops each option with no `label`. Only the JSON value
 * `true` of `blocking` makes a blocking decision.
 *
 * @returns the fields of the decision, or the reason for the refusal
 */
export function parseOpen(input: Readonly<Record<string, unknown>>): Draft | string {
  const { title, question, context, recommendation, options, blocking } = input

  if (typeof title !== 'string' || title.trim() === '' || typeof question !== 'string' || question.trim() === '') {
    return 'decision_open needs a title and a question.'
  }

  return {
    title: title.slice(0, TITLE_CHARS),
    question,
    ...(typeof context === 'string' ? { context } : {}),
    ...(typeof recommendation === 'string' ? { recommendation } : {}),
    options: Array.isArray(options) ? options.flatMap(parseOption) : [],
    ...(blocking === true ? { blocking } : {}),
  }
}

/** The count of the blocking tool decisions of `decisions`. */
export function blockingCount(decisions: readonly Decision[]): number {
  return decisions.filter(decision => decision.blocking === true).length
}

/** The text `<id> (<title>)` of each tool decision, joined with commas. */
export function openList(decisions: readonly Decision[]): string {
  return decisions
    .filter(decision => decision.source === 'tool')
    .map(decision => `${decision.id} (${decision.title})`)
    .join(', ')
}

/**
 * How long ago a decision was asked, such as `asked 2 h ago`.
 *
 * @param askedAt the clock time of the question, in milliseconds
 * @param now the clock time now, in milliseconds
 */
export function age(askedAt: number, now: number): string {
  const minutes = Math.floor((now - askedAt) / 60_000)

  if (minutes < 1) {
    return 'asked just now'
  }
  if (minutes < 60) {
    return `asked ${minutes} min ago`
  }
  const hours = Math.floor(minutes / 60)

  return hours < 24 ? `asked ${hours} h ago` : `asked ${Math.floor(hours / 24)} d ago`
}

/** Where a decision was asked, and its kind: `by the model`, `by the model, blocking`, or `in a question dialog`. */
export function sourceLabel(decision: Decision): string {
  if (decision.source === 'ask') {
    return 'in a question dialog'
  }

  return decision.blocking === true ? 'by the model, blocking' : 'by the model'
}

/** The last segment of the path `project`, or the whole path when it has no segment. */
export function folderName(project: string): string {
  return project.split(/[\\/]/).filter(segment => segment !== '').pop() ?? project
}

/** The text that an answer Button puts in the prompt box. */
export function fillText(decision: Decision, option: DecisionOption): string {
  return `Decision ${decision.id} (${decision.title}): ${option.label}`
}

/** The most options that the question dialog takes. */
const ASK_OPTIONS = 4

/**
 * The tool decisions, with any count of options, the blocking decisions
 * first. Each kind keeps its order. The model writes options for a decision
 * with fewer than two.
 */
export function askableDecisions(decisions: readonly Decision[]): Decision[] {
  const tools = decisions.filter(decision => decision.source === 'tool')

  return [...tools.filter(decision => decision.blocking === true), ...tools.filter(decision => decision.blocking !== true)]
}

/** The tool decisions of `held` whose question is the question of an entry of `questions`, the input of `AskUserQuestion`. */
export function askedDecisions(questions: readonly unknown[], held: readonly Decision[]): Decision[] {
  const asked = questions.map(entry => fieldsOf(entry).question)

  return held.filter(decision => decision.source === 'tool' && asked.includes(decision.question))
}

/** The request that tells the model to ask `decisions` with `AskUserQuestion`, each decision in full. */
export function askPrompt(decisions: readonly Decision[]): string {
  // A stored decision of an earlier session is not in the context of the model.
  const list = decisions.map(({ id, title, question, options }) => ({ id, title, question, options }))

  return [
    'The circle-back plugin sends this request. It covers each decision of the list, blocking or not.',
    'Ask the user the open circle-back decisions of the list with the AskUserQuestion tool.',
    'Skip each decision of the list that is already closed.',
    'A decision that is not blocking is in the list because the user asked for it, so ask it too.',
    'Use the question, the option labels, and the option descriptions of each decision with no change.',
    `For a decision with more than ${ASK_OPTIONS} options, use the first ${ASK_OPTIONS}.`,
    'For a decision with fewer than two options, keep the given option first, if there is one.',
    `Then write options of your own, to 2 to ${ASK_OPTIONS} options in total.`,
    'Mark each option that you wrote with "(suggested)" at the end of its label.',
    'The dialog adds an Other field, where the user can type a free answer.',
    'Ask at most 4 decisions in one call, and ask the rest in a next call.',
    'After each call, call decision_close for each decision that the user answered.',
    'Leave a decision open when the user gives no answer.',
    `Decisions: ${JSON.stringify(list)}`,
  ].join('\n')
}

/** The most options that the expanded band draws. The digits 1 to 9 answer them on a tool decision. */
export const BAND_OPTIONS = 9

/** The fixed rows of the expanded band: two border rows, the tab row, the title row, and the last row. */
const FIXED_ROWS = 5

/** `title` cut to `chars` characters, with `…` as the last one. */
export function tabTitle(title: string, chars: number): string {
  return title.length <= chars ? title : `${title.slice(0, chars - 1)}…`
}

/**
 * The text after `⟲ Circle back` in the transcript row of a call of
 * `decision_open` or `decision_close`. Each run of line breaks becomes one
 * space, so the row stays one line. Then a title is cut to `TITLE_CHARS`.
 *
 * @param isOpen true for `decision_open`, and false for `decision_close`
 * @param input the input of the call, as the model sent it
 */
export function chatRow(isOpen: boolean, input: unknown): string {
  const { title, answer } = fieldsOf(input)
  const oneLine = (text: string) => text.replace(/[\r\n]+/g, ' ')

  if (isOpen) {
    return typeof title === 'string' ? ` · opened: ${tabTitle(oneLine(title), TITLE_CHARS)}` : ' · opened a decision'
  }
  return typeof answer === 'string' ? ` · closed: ${oneLine(answer)}` : ' · closed a decision'
}

/**
 * Shares the rows that the expanded band has left among the question, the
 * recommendation, and the context, one row each in rounds. A part that the
 * decision does not have takes no row.
 *
 * @param rows the rows that the whole band may take
 */
export function bandLines(decision: Decision, rows: number): BandLines {
  const lines: BandLines = { question: 0, recommendation: 0, context: 0 }
  const parts = (['question', 'recommendation', 'context'] as const).filter(part => decision[part] !== undefined)
  const left = Math.max(rows - FIXED_ROWS - Math.min(decision.options.length, BAND_OPTIONS), 1)

  for (let row = 0; row < left; row += 1) {
    const part = parts[row % parts.length] ?? 'question'

    lines[part] += 1
  }

  return lines
}

/**
 * The id `by` places after `selected` in `ids`, around each end. An id that
 * `ids` does not hold counts as the first one.
 *
 * @returns the id, or undefined when `ids` is empty
 */
export function stepId(ids: readonly string[], selected: string | undefined, by: number): string | undefined {
  const at = Math.max(ids.indexOf(selected ?? ''), 0)

  return ids[(((at + by) % ids.length) + ids.length) % ids.length]
}
