import type { ToolCallResult } from 'claude-code'
import { expect, test } from 'claude-code/testing'
import type { Engine, FoundElement } from 'claude-code/testing'
import {
  COLOUR,
  ENGINE,
  LIST,
  NAME,
  OTHER_ROOT,
  QUESTIONS,
  TYPED,
  answered,
  ask,
  band,
  dialog,
  open,
  pause,
  shownOf,
  start,
  stored,
  terminalBand,
  until,
} from './setup'

/** The first text of the toast when the request to the model does not enter. */
const NOT_SENT = 'circle-back could not send the request: '

/** A tool decision with no option: the model writes the options of the dialog. */
const PORT = {
  title: 'Pick a port',
  question: 'Which port does the server take?',
  recommendation: 'Port 8080, because it needs no root.',
}

/**
 * The parts of the request that tell the model what to do with a decision
 * with fewer than two options: write options to 2 to 4 in total, mark each
 * option that it wrote, and leave a free answer to the Other field.
 */
const WRITE_OPTIONS: Record<string, RegExp> = {
  'fewer than two options': /\b(fewer|less) than (two|2) options\b/i,
  '2 to 4 options in total': /\b(2|two) (to|and) (4|four)\b/i,
  'mark each option that the model wrote': /\bmark/i,
  'the Other field': /\bOther\b/,
}

/** Checks that the request `text` holds each part of `WRITE_OPTIONS`. */
function expectWriteOptions(text: string): void {
  for (const [part, pattern] of Object.entries(WRITE_OPTIONS)) {
    expect({ part, isFound: pattern.test(text) }).toEqual({ part, isFound: true })
  }
}

/** Whether `text` holds the decision id `id` as a whole word: an id can start with another id. */
function holdsId(text: string, id: string): boolean {
  return new RegExp(`\\b${id}\\b`).test(text)
}

/** What the dialog answers when the user presses Esc. */
const DISMISSED = {
  result: 'The user dismissed the dialog.',
  text: 'The user dismissed the dialog.',
  isError: true,
} as unknown as ToolCallResult

/** What the dialog answers when the user picks `label` for `question`, or types it under "Other". */
function picked(question: string, label: string): ToolCallResult {
  return { result: { questions: [], answers: { [question]: label } } } as unknown as ToolCallResult
}

/** The keys of the tab Buttons that the terminal band shows now. */
async function tabKeys($: Engine): Promise<(string | undefined)[]> {
  return (await band($)).buttons.map(found => found.key).filter(key => key?.startsWith('tab-'))
}

test('with NAME open, a call of AskUserQuestion by the model with the question of NAME and the first of QUESTIONS adds one ask decision only: while the call waits, the band shows ⟲ 2, and after it ⟲ 1', async ($, on) => {
  const asked = dialog(on)
  await start($, on)
  answered(await open($, NAME))
  const [first] = QUESTIONS
  // The model gives NAME a header of its own: the guard reads the question only.
  const call = $.tool.call({
    tool: 'AskUserQuestion',
    questions: [
      {
        question: NAME.question,
        header: 'Name',
        options: NAME.options.map(option => ({ label: option.label, description: option.description })),
        multiSelect: false,
      },
      ...(first === undefined ? [] : [first]),
    ],
  })
  await asked.reached

  expect(asked.questions[0]).toHaveLength(2)
  expect((await band($)).text).toBe(terminalBand(2))

  asked.end(picked(NAME.question, 'circle-back'))
  await call

  expect((await band($)).text).toBe(terminalBand(1))
})

test('with only COLOUR open, /circle-back answers ⟲ 1 to circle back on, raises one prompt.submit that names the id, the question, and the option of COLOUR, and the band shows ⟲ 1 and no Button. After a decision_open of NAME, /circle-back answers ⟲ 2 to circle back on, and raises a second prompt.submit that names AskUserQuestion, decision_close, the id, the question, and the descriptions of NAME, and the id and the question of COLOUR. No call of the dialog, no toast, and the band shows ⟲ 2 and no Button', async ($, on) => {
  const asked = dialog(on)
  const records = await start($, on)
  const colour = answered(await open($, COLOUR))

  // COLOUR has one option: the model writes the other options of the dialog.
  expect((await $.command.run(TYPED)).text).toBe('⟲ 1 to circle back on')

  await until(() => records.submits.length === 1, 'prompt.submit for COLOUR')
  await pause()

  const [first = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(first, colour.id)).toBe(true)
  expect(first).toContain(COLOUR.question)

  for (const option of COLOUR.options) {
    expect(first).toContain(option.label)
  }
  expect(await tabKeys($)).toEqual([])
  expect((await band($)).text).toBe(terminalBand(1))
  expect(records.toasts).toEqual([])

  const name = answered(await open($, NAME))

  expect((await $.command.run(TYPED)).text).toBe('⟲ 2 to circle back on')

  await until(() => records.submits.length === 2, 'prompt.submit for NAME and COLOUR')
  await pause()

  const [, text = ''] = records.submits

  expect(records.submits).toHaveLength(2)
  expect(text).toContain('AskUserQuestion')
  expect(text).toContain('decision_close')
  expect(text).toContain(name.id)
  expect(text).toContain(NAME.question)

  for (const option of NAME.options) {
    expect(text).toContain(option.label)
    expect(text).toContain(option.description)
  }
  // Both ids come from the same clock time, so the id of NAME starts with the id of COLOUR.
  expect(holdsId(text, colour.id)).toBe(true)
  expect(text).toContain(COLOUR.question)
  expect(asked.runs()).toBe(0)
  expect(records.toasts).toEqual([])

  // The request goes to the model, so the band collapses to its count.
  const seen = await band($)

  expect(seen.text).toBe(terminalBand(2))
  expect(seen.buttons).toEqual([])
})

test('with NAME open, a prompt.submit that answers { drop: busy } raises a toast that starts with circle-back could not send the request: and holds busy. When prompt.submit throws, a second /circle-back raises a second toast with the same start', async ($, on) => {
  const records = await start($, on, { submitDrop: 'busy' })
  answered(await open($, NAME))

  await $.command.run(TYPED)
  await until(() => records.toasts.length === 1, 'toast for the dropped request')

  expect(records.toasts[0]?.startsWith(NOT_SENT)).toBe(true)
  expect(records.toasts[0]).toContain('busy')
  expect(records.submits).toHaveLength(1)

  records.rejectNext('prompt.submit')
  await $.command.run(TYPED)
  await until(() => records.toasts.length === 2, 'toast for the refused request')

  expect(records.toasts[1]?.startsWith(NOT_SENT)).toBe(true)
  expect(records.submits).toHaveLength(1)
})

test('with NAME open, /circle-back list answers ⟲ 1 to circle back on, shows the Button tab-<id>, and raises no prompt.submit. /circle-back dialog then gives the same answer, as a word that names nothing, and raises one prompt.submit. The band then shows ⟲ 1 and no Button', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))

  expect((await $.command.run(LIST)).text).toBe('⟲ 1 to circle back on')
  expect(await tabKeys($)).toEqual([`tab-${name.id}`])

  await pause()

  expect(records.submits).toEqual([])
  expect((await $.command.run({ ...TYPED, args: 'dialog' })).text).toBe('⟲ 1 to circle back on')

  await until(() => records.submits.length === 1, 'prompt.submit')
  await pause()

  expect(records.submits).toHaveLength(1)

  // The band was expanded: the request collapses it to its count.
  const seen = await band($)

  expect(seen.text).toBe(terminalBand(1))
  expect(seen.buttons).toEqual([])
})

test('with NAME open, while a call of AskUserQuestion by the model with QUESTIONS waits, /circle-back raises one prompt.submit. Its text holds the question of NAME, and the question of no entry of QUESTIONS', async ($, on) => {
  const asked = dialog(on)
  const records = await start($, on)
  answered(await open($, NAME))
  const call = ask($)
  await asked.reached

  await $.command.run(TYPED)
  await until(() => records.submits.length === 1, 'prompt.submit')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(text).toContain(NAME.question)

  // The open dialog of the model takes the answers of its own questions.
  for (const entry of QUESTIONS) {
    expect(text).not.toContain(entry.question)
  }

  asked.end(DISMISSED)
  await call
})

test('with PORT (no option) and COLOUR (one option) open, /circle-back answers ⟲ 2 to circle back on, and raises one prompt.submit. Its text names the ids and the questions of both, the option of COLOUR, and tells the model to write options to 2 to 4 in total for a decision with fewer than two options, to mark each option that it wrote, and that the Other field takes a free answer. No call of the dialog, no toast, and the band shows ⟲ 2 and no Button', async ($, on) => {
  const asked = dialog(on)
  const records = await start($, on)
  const port = answered(await open($, PORT))
  const colour = answered(await open($, COLOUR))

  expect((await $.command.run(TYPED)).text).toBe('⟲ 2 to circle back on')

  await until(() => records.submits.length === 1, 'prompt.submit')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, port.id)).toBe(true)
  expect(text).toContain(PORT.question)
  expect(holdsId(text, colour.id)).toBe(true)
  expect(text).toContain(COLOUR.question)

  for (const option of COLOUR.options) {
    expect(text).toContain(option.label)
  }
  expectWriteOptions(text)
  expect(asked.runs()).toBe(0)
  expect(records.toasts).toEqual([])

  // The request goes to the model, so the band does not expand as the list.
  const seen = await band($)

  expect(seen.text).toBe(terminalBand(2))
  expect(seen.buttons).toEqual([])
})

test('with PORT (no option) open, while a call of AskUserQuestion by the model with QUESTIONS waits, /circle-back answers ⟲ 3 to circle back on, and raises one prompt.submit. Its text holds the question of PORT, and the question of no entry of QUESTIONS. The band shows ⟲ 3 and no Button', async ($, on) => {
  const asked = dialog(on)
  const records = await start($, on)
  answered(await open($, PORT))
  const call = ask($)
  await asked.reached

  expect((await $.command.run(TYPED)).text).toBe('⟲ 3 to circle back on')

  await until(() => records.submits.length === 1, 'prompt.submit')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(text).toContain(PORT.question)

  // The open dialog of the model takes the answers of its own questions.
  for (const entry of QUESTIONS) {
    expect(text).not.toContain(entry.question)
  }
  const seen = await band($)

  expect(seen.text).toBe(terminalBand(3))
  expect(seen.buttons).toEqual([])

  asked.end(DISMISSED)
  await call
})

test('with COLOUR open and one stored decision of OTHER_ROOT, /circle-back answers ⟲ 1 to circle back on · 1 in other projects, and raises one prompt.submit that names COLOUR, and not the id or the question of the other decision. The band shows the count and no Button', async ($, on) => {
  const other = stored('dother', OTHER_ROOT)
  const records = await start($, on, { store: { 'decision:dother': other } })
  const colour = answered(await open($, COLOUR))

  expect((await $.command.run(TYPED)).text).toBe('⟲ 1 to circle back on · 1 in other projects')

  await until(() => records.submits.length === 1, 'prompt.submit')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, colour.id)).toBe(true)
  expect(text).toContain(COLOUR.question)
  expect(holdsId(text, 'dother')).toBe(false)
  expect(text).not.toContain(String(other.question))

  const seen = await band($)

  expect(seen.text).toBe('⟲ 1 to circle back on · 1 in other projects · ctrl+x c')
  expect(seen.buttons).toEqual([])
})

/** The question of NAME as the model asks it in the dialog, with a header that is not the title of NAME. */
const NAME_ASKED = {
  question: NAME.question,
  header: 'Name',
  options: NAME.options,
  multiSelect: false,
}

/** Mounts the dialog of the model on the terminal with `questions`, and reads what it drew. */
async function dialogRows($: Engine, questions: unknown[]): Promise<{ shown: string[]; rows: FoundElement[] }> {
  const ui = await $.ui.mount({
    plugin: 'circle-back',
    surface: 'terminal',
    component: 'AskUserQuestion',
    props: { tool: 'AskUserQuestion', questions },
  })
  const shown = shownOf(await ui.drawn())
  const rows = (await ui.findAll({ type: 'Text' })).filter(found => found.text.startsWith(`${NAME.title}: `))
  await ui.unmount()

  return { shown, rows }
}

test('with NAME open, the dialog of the model with the question of NAME shows Pick a name: Recommendation: <recommendation>, then the dim Pick a name: <context>, each with wrap truncate-end, then the node of the engine once. With the first of QUESTIONS only, it shows the node of the engine and no Recommendation:', async ($, on) => {
  await start($, on)
  answered(await open($, NAME))
  const [first] = QUESTIONS

  const asked = await dialogRows($, [NAME_ASKED])
  const recommendation = `${NAME.title}: Recommendation: ${NAME.recommendation}`
  const context = `${NAME.title}: ${NAME.context}`

  expect(asked.shown).toEqual([recommendation, context, ENGINE])
  expect(asked.rows.map(found => found.text)).toEqual([recommendation, context])
  expect(asked.rows.filter(found => found.text === context).some(found => found.props.dimColor === true)).toBe(true)

  for (const row of asked.rows) {
    expect(row.props.wrap).toBe('truncate-end')
  }

  const other = await dialogRows($, [first])

  expect(other.shown).toEqual([ENGINE])
  expect(other.rows).toEqual([])
  expect(other.shown.some(text => text.includes('Recommendation:'))).toBe(false)
})
