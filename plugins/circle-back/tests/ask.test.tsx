import type { ToolCallResult } from 'claude-code'
import { expect, test } from 'claude-code/testing'
import { PANE, QUESTIONS, answered, ask, band, dialog, open, start, terminalBand } from './setup'

/** The tool decision that each case opens first. */
const NAME = {
  title: 'Pick a name',
  question: 'Which name does the tool take?',
  options: [{ label: 'circle-back' }, { label: 'decisions-pane' }],
}

/** What the dialog answers when the user picks the first option of each question. */
const PICKED = {
  result: {
    questions: QUESTIONS,
    answers: { 'Which store does the cache use?': 'Memory', 'Which log level is the default?': 'Info' },
  },
} as unknown as ToolCallResult

/** What the dialog answers when the user dismisses it. */
const DISMISSED = {
  result: 'The user dismissed the dialog.',
  text: 'The user dismissed the dialog.',
  isError: true,
} as unknown as ToolCallResult

test('while the call waits, the band shows ⟲ 3 to circle back on, the pane shows the two headers and has Buttons for the tool decision only, and no ui.open was raised. After the call, the band shows ⟲ 1 to circle back on, the call resolves to the value that the test hook answered, and no new store.set and no ui.close was raised', async ($, on) => {
  const asked = dialog(on)
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const setCount = records.sets.length

  const call = ask($)
  await asked.reached

  expect((await band($)).text).toBe(terminalBand(3))

  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })

  for (const question of QUESTIONS) {
    expect(await ui.findAll({ text: question.header })).not.toHaveLength(0)
    expect(await ui.findAll({ text: question.question })).not.toHaveLength(0)

    // The dialog takes the answer: each option is a Text, not a Button.
    for (const option of question.options) {
      expect(await ui.findAll({ type: 'Text', text: option.label })).not.toHaveLength(0)
    }
  }
  const ages = await ui.findAll({ type: 'Text', text: 'asked just now, in a question dialog' })

  expect(ages.length).toBeGreaterThanOrEqual(QUESTIONS.length)

  const keys = (await ui.findAll({ type: 'Button' })).map(button => button.key).sort()

  expect(keys).toEqual([`answer-${name.id}-0`, `answer-${name.id}-1`, `done-${name.id}`].sort())
  await ui.unmount()
  expect(records.opens).toEqual([])

  asked.end(PICKED)

  expect(await call).toEqual(PICKED)
  expect(asked.runs()).toBe(1)
  expect((await band($)).text).toBe(terminalBand(1))
  expect(records.sets).toHaveLength(setCount)
  expect(records.deletes).toEqual([])
  expect(records.closes).toEqual([])
})

test('when the test hook answers { isError: true }, the band shows ⟲ 1 to circle back on after the call', async ($, on) => {
  const asked = dialog(on)
  await start($, on)
  answered(await open($, NAME))

  const call = ask($)
  await asked.reached

  expect((await band($)).text).toBe(terminalBand(3))

  asked.end(DISMISSED)

  expect(await call).toEqual(DISMISSED)
  expect((await band($)).text).toBe(terminalBand(1))
})

test('when the test hook throws, the band shows ⟲ 1 to circle back on after the call', async ($, on) => {
  const asked = dialog(on)
  await start($, on)
  answered(await open($, NAME))

  const call = ask($)
  await asked.reached

  expect((await band($)).text).toBe(terminalBand(3))

  asked.end(new Error('the dialog failed'))

  // The failed dialog may reject the call: only the count matters here.
  await call.then(
    () => undefined,
    () => undefined,
  )

  expect((await band($)).text).toBe(terminalBand(1))
})
