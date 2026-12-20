import { expect, test } from 'claude-code/testing'
import {
  BAND,
  COLOUR,
  ENGINE_COMMAND_TEXT,
  LIST,
  NAME,
  OTHER_ROOT,
  PANE,
  PANE_ID,
  ROOT,
  TYPED,
  answered,
  band,
  close,
  engineDraws,
  open,
  start,
  stored,
  terminalBand,
} from './setup'

const NOTHING = 'Nothing to circle back on.'

/** The toast of a press of `open` or of `/circle-back` when `ui.open` rejects: the prefix and an error. */
const OPEN_FAILED = /^circle-back could not open its pane: \S/

/** The toast of a press of `done-<id>` when `store.delete` rejects: the prefix and an error. */
const CLOSE_FAILED = /^circle-back could not close the decision: \S/

const SURFACES = ['terminal', 'desktop', 'vscode', 'mobile'] as const

/** The error of a rejected press as a string, or undefined when the press resolved. */
function rejection(press: Promise<unknown>): Promise<string | undefined> {
  return press.then(
    () => undefined,
    (error: unknown) => String(error),
  )
}

test('with no decision, the band shows engine. After one open, the terminal band shows ⟲ 1 to circle back on · ctrl+x c in a round border with no Button, and the desktop band shows ⟲ 1 to circle back on and the Button open. After a second open, the terminal band shows ⟲ 2 to circle back on · ctrl+x c. No ui.open and no ui.status was raised', async ($, on) => {
  engineDraws(on)
  const records = await start($, on)

  const empty = await band($)

  expect(empty.text).toBe('engine')
  expect(empty.buttons).toEqual([])

  answered(await open($, NAME))
  const one = await band($)

  expect(one.text).toBe(terminalBand(1))
  expect(one.border?.style).toBe('round')
  expect(one.border?.text).toContain('⟲ 1 to circle back on')
  expect(one.buttons).toEqual([])

  const desktop = await band($, {}, 'desktop')

  expect(desktop.text).toBe('⟲ 1 to circle back on')
  expect(desktop.button?.text).toBe('Open')

  answered(await open($, COLOUR))

  expect((await band($)).text).toBe(terminalBand(2))
  expect(records.opens).toEqual([])
  expect(records.statuses).toEqual([])
})

test('after session.start with one stored decision of the project and one of another project, the band shows ⟲ 1 to circle back on · 1 in other projects, and no ui.open was raised. With hasSurvey: true, the band shows engine', async ($, on) => {
  engineDraws(on)
  const store = {
    'decision:dkept': stored('dkept', ROOT),
    'decision:dother': stored('dother', OTHER_ROOT),
  }
  const records = await start($, on, { store })

  expect((await band($)).text).toBe('⟲ 1 to circle back on · 1 in other projects · ctrl+x c')
  expect(records.opens).toEqual([])

  // The band shows in the view of an agent too.
  expect((await band($, { view: { agentId: 'a1' } })).text).toBe(
    '⟲ 1 to circle back on · 1 in other projects · ctrl+x c',
  )

  const survey = await band($, { hasSurvey: true })

  expect(survey.text).toBe('engine')
  expect(survey.button).toBeUndefined()
  expect(records.opens).toEqual([])
  expect(records.statuses).toEqual([])
})

test("in a desktop session, a press of open on the desktop band raises ui.open once, with the id circle-back, focus: true, and closeOnEscape: true. Then /circle-back raises ui.open once more, with placement: 'full'", async ($, on) => {
  const records = await start($, on, { surfaces: ['desktop'] })
  answered(await open($, NAME))
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })

  await ui.press({ key: 'open' })
  await ui.unmount()

  expect(records.opens).toHaveLength(1)
  const [opened] = records.opens
  expect(opened).toMatchObject({ id: PANE_ID, title: 'Circle back', focus: true, closeOnEscape: true })
  expect(opened?.holdToasts).toBeUndefined()

  await $.command.run(TYPED)

  expect(records.opens).toHaveLength(2)
  expect(records.opens[1]).toMatchObject({ id: PANE_ID, focus: true, closeOnEscape: true, placement: 'full' })
  expect(records.closes).toEqual([])
  expect(records.deletes).toEqual([])
})

test('with two decisions, the mounted pane shows the question, the recommendation, and one Button for each option of each decision, on terminal, desktop, vscode, and mobile', async ($, on) => {
  await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))
  const shown = [
    { id: name.id, input: NAME },
    { id: colour.id, input: COLOUR },
  ]

  for (const surface of SURFACES) {
    const ui = await $.ui.mount({ ...PANE, surface })

    for (const { id, input } of shown) {
      expect(await ui.findAll({ text: input.title })).not.toHaveLength(0)
      expect(await ui.findAll({ text: input.question })).not.toHaveLength(0)
      expect(await ui.findAll({ text: input.recommendation })).not.toHaveLength(0)

      for (const [index, option] of input.options.entries()) {
        const button = await ui.find({ type: 'Button', key: `answer-${id}-${index}` })

        expect(button?.text).toContain(option.label)
      }
      expect(await ui.find({ type: 'Button', key: `done-${id}` })).toBeDefined()
    }
    // The clock did not move since the opens.
    const ages = await ui.findAll({ type: 'Text', text: 'asked just now, by the model' })

    expect(ages.length).toBeGreaterThanOrEqual(shown.length)
    expect(await ui.findAll({ text: 'Recommendation:' })).not.toHaveLength(0)
    expect(await ui.findAll({ text: NAME.context })).not.toHaveLength(0)

    for (const option of NAME.options) {
      expect(await ui.findAll({ text: option.description })).not.toHaveLength(0)
    }
    const answers = (await ui.findAll({ type: 'Button' })).filter(button => button.key?.startsWith('answer-'))

    expect(answers).toHaveLength(NAME.options.length + COLOUR.options.length)
    await ui.unmount()
  }
})

test("a press of answer-<id>-0 raises prompt.fill with the label, the id, and mode: 'append', and raises no ui.close", async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })

  await ui.press({ key: `answer-${name.id}-0` })
  await ui.press({ key: `answer-${name.id}-1` })
  await ui.press({ key: `answer-${colour.id}-0` })
  await ui.unmount()

  expect(records.fills).toEqual([
    { text: `Decision ${name.id} (Pick a name): circle-back`, mode: 'append' },
    { text: `Decision ${name.id} (Pick a name): decisions-pane`, mode: 'append' },
    { text: `Decision ${colour.id} (Pick a colour): Accent`, mode: 'append' },
  ])
  expect(records.closes).toEqual([])
  expect(records.toasts).toEqual([])

  // An answer fills the prompt box only: each decision stays open.
  expect(records.deletes).toEqual([])
  expect((await band($)).text).toBe(terminalBand(2))
})

test('when prompt.fill answers { isFilled: false }, the press raises ui.toast', async ($, on) => {
  const records = await start($, on, { isFilled: false })
  const name = answered(await open($, NAME))
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })

  await ui.press({ key: `answer-${name.id}-0` })
  await ui.unmount()

  expect(records.fills).toHaveLength(1)
  expect(records.toasts).toEqual(['The prompt box did not take the answer.'])
  expect(records.deletes).toEqual([])
})

test('with two decisions, a press of done-<id> deletes the store key of that decision, the band shows ⟲ 1 to circle back on, and no ui.close was raised. Then decision_close of the other decision raises ui.close with the id circle-back', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })

  await ui.press({ key: `done-${name.id}` })
  await ui.unmount()

  expect(records.deletes.map(removal => removal.key)).toEqual([`decision:${name.id}`])
  expect(Object.keys(records.stored())).toEqual([`decision:${colour.id}`])
  expect((await band($)).text).toBe(terminalBand(1))
  expect(records.closes).toEqual([])

  expect(answered(await close($, colour.id))).toEqual({ id: colour.id, pending: 0 })
  expect(records.closes).toEqual([PANE_ID])
  expect(records.stored()).toEqual({})

  const emptied = await $.ui.mount({ ...PANE, surface: 'terminal' })

  expect((await emptied.find({ type: 'Text' }))?.text).toBe(NOTHING)
  expect(await emptied.find({ type: 'Button' })).toBeUndefined()
  await emptied.unmount()
})

test('in a terminal session with two stored decisions of the project and one of another project, /circle-back list answers ⟲ 2 to circle back on · 1 in other projects and raises no ui.open. With an empty store, /circle-back raises no ui.open and answers Nothing to circle back on.', async ($, on) => {
  const records = await start($, on)

  expect(records.commands.map(command => command.name)).toContain('circle-back')

  const none = await $.command.run(TYPED)

  expect(none.text).toBe(NOTHING)
  expect(records.opens).toEqual([])

  // Another session of the project stores two decisions, and one session of
  // another project stores one.
  records.put('decision:dfirst', stored('dfirst', ROOT))
  records.put('decision:dsecond', stored('dsecond', ROOT))
  records.put('decision:dother', stored('dother', OTHER_ROOT))

  const two = await $.command.run(LIST)

  expect(two.text).not.toBe(ENGINE_COMMAND_TEXT)
  expect(two.text).toBe('⟲ 2 to circle back on · 1 in other projects')

  // The terminal expands the band in place of the pane.
  expect(records.opens).toEqual([])
})

test('in a desktop session, when ui.open rejects, a press of open on the desktop band raises ui.toast with circle-back could not open its pane: , and /circle-back then answers circle-back could not open its pane. The terminal band shows ⟲ 1 to circle back on · ctrl+x c', async ($, on) => {
  const records = await start($, on, { surfaces: ['desktop'] })
  answered(await open($, NAME))
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })

  records.rejectNext('ui.open')
  const pressed = await rejection(ui.press({ key: 'open' }))
  await ui.unmount()

  expect(records.toasts).toHaveLength(1)
  expect(records.toasts[0]).toMatch(OPEN_FAILED)
  expect(pressed).toBeUndefined()

  records.rejectNext('ui.open')
  const typed = await $.command.run(TYPED)

  expect(typed.text).toBe('circle-back could not open its pane.')
  expect(records.toasts).toHaveLength(2)
  expect(records.toasts[1]).toMatch(OPEN_FAILED)
  expect(records.opens).toEqual([])

  // The decision stays open.
  expect((await band($)).text).toBe(terminalBand(1))
})

test('when ui.close rejects, decision_close of the last decision returns pending: 0, the store is empty, and the pane shows Nothing to circle back on.', async ($, on) => {
  engineDraws(on)
  const records = await start($, on)
  const name = answered(await open($, NAME))

  records.rejectNext('ui.close')

  expect(answered(await close($, name.id))).toEqual({ id: name.id, pending: 0 })
  expect(records.stored()).toEqual({})
  expect((await band($)).text).toBe('engine')

  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })

  expect((await pane.find({ type: 'Text' }))?.text).toBe(NOTHING)
  expect(await pane.find({ type: 'Button' })).toBeUndefined()
  await pane.unmount()
})

test('when store.delete rejects, a press of done-<id> raises ui.toast, the store keeps the key, and the pane shows done-<id>', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })

  records.rejectNext('store.delete')
  const pressed = await rejection(ui.press({ key: `done-${name.id}` }))
  await ui.unmount()

  expect(records.toasts).toHaveLength(1)
  expect(records.toasts[0]).toMatch(CLOSE_FAILED)
  expect(pressed).toBeUndefined()
  expect(Object.keys(records.stored())).toEqual([`decision:${name.id}`])
  expect(records.closes).toEqual([])

  const after = await $.ui.mount({ ...PANE, surface: 'terminal' })

  expect(await after.find({ type: 'Button', key: `done-${name.id}` })).toBeDefined()
  await after.unmount()
  expect((await band($)).text).toBe(terminalBand(1))
})

test('when prompt.fill rejects, the press raises ui.toast with The prompt box did not take the answer.', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })

  records.rejectNext('prompt.fill')
  const pressed = await rejection(ui.press({ key: `answer-${name.id}-0` }))
  await ui.unmount()

  expect(records.toasts).toEqual(['The prompt box did not take the answer.'])
  expect(pressed).toBeUndefined()

  // The answer changes nothing else: the decision stays open.
  expect(records.deletes).toEqual([])
  expect(records.closes).toEqual([])
  expect((await band($)).text).toBe(terminalBand(1))
})
