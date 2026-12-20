import type { ToolCallResult } from 'claude-code'
import { expect, test } from 'claude-code/testing'
import type { Engine, FoundElement } from 'claude-code/testing'
import {
  BAND,
  COLOUR,
  LIST,
  NAME,
  OTHER_ROOT,
  PANE_ID,
  QUESTIONS,
  ROOT,
  TYPED,
  answered,
  ask,
  band,
  close,
  dialog,
  engineDraws,
  open,
  refused,
  start,
  stored,
  terminalBand,
} from './setup'
import { stepId } from '../hooks/decisions'

/** The dim hint of the last row for a tool decision. */
const TOOL_HINT = '1-9 answer · ctrl+x n/p tab · ctrl+x c close'

/** The dim hint of the last row for an ask decision. */
const ASK_HINT = 'answer in the dialog · ctrl+x n/p tab · ctrl+x c close'

/** What the band drew on one terminal mount: its Buttons and its Texts, in document order. */
type Seen = { buttons: FoundElement[]; texts: FoundElement[] }

/** Mounts the band once on the terminal with `props` over the props of `BAND`. */
async function look(
  $: Engine,
  props: { maxRows?: number; bodyColumns?: number } = {},
): Promise<Seen> {
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal', props: { ...BAND.props, ...props } })
  const buttons = await ui.findAll({ type: 'Button' })
  const texts = await ui.findAll({ type: 'Text' })
  await ui.unmount()

  return { buttons, texts }
}

/** Mounts the band on the terminal, presses the Button `key`, and unmounts. */
async function press($: Engine, key: string): Promise<void> {
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  await ui.press({ key })
  await ui.unmount()
}

/** The keys of the Buttons, in document order. */
function keys(seen: Seen): (string | undefined)[] {
  return seen.buttons.map(button => button.key)
}

/** The Button `key`, or undefined. */
function button(seen: Seen, key: string): FoundElement | undefined {
  return seen.buttons.find(found => found.key === key)
}

/** The Texts whose whole text is `text`. */
function textsOf(seen: Seen, text: string): FoundElement[] {
  return seen.texts.filter(found => found.text === text)
}

/** The keys of the tab Buttons whose Text child has the prop `mark` set to true. */
function markedTabs(seen: Seen, mark: 'inverse' | 'dimColor'): (string | undefined)[] {
  return seen.buttons
    .filter(found => found.key?.startsWith('tab-'))
    .filter(found =>
      found.children.some(child => {
        const { type, props } = (child ?? {}) as { type?: unknown; props?: Record<string, unknown> }

        return type === 'Text' && props?.[mark] === true
      }),
    )
    .map(found => found.key)
}

/** The keys of the tab Buttons whose Text child has `inverse`. */
function inverseTabs(seen: Seen): (string | undefined)[] {
  return markedTabs(seen, 'inverse')
}

/** Whether any Text or Button of the band shows `text` within its text. */
function showsAnywhere(seen: Seen, text: string): boolean {
  return [...seen.buttons, ...seen.texts].some(found => found.text.includes(text))
}

test('with two decisions, /circle-back list raises no ui.open. The band shows two tabs, and the first one is inverse. It shows the question, the context, and the recommendation of the first decision, the answer Buttons with the hotkeys 1 and 2, and done-<id> with the hotkey 0. It does not show the second question', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))

  await $.command.run(LIST)

  expect(records.opens).toEqual([])

  const seen = await look($)

  expect(keys(seen)).toEqual([
    `tab-${name.id}`,
    `tab-${colour.id}`,
    `answer-${name.id}-0`,
    `answer-${name.id}-1`,
    `done-${name.id}`,
  ])
  expect(button(seen, `tab-${name.id}`)?.props.label).toBe(NAME.title)
  expect(button(seen, `tab-${colour.id}`)?.props.label).toBe(COLOUR.title)
  expect(button(seen, `tab-${name.id}`)?.text).toBe(` ${NAME.title} `)
  expect(button(seen, `tab-${colour.id}`)?.text).toBe(` ${COLOUR.title} `)
  expect(inverseTabs(seen)).toEqual([`tab-${name.id}`])

  expect(textsOf(seen, 'Pick a name · asked just now, by the model')).toHaveLength(1)
  // At maxRows 12, five fixed rows and two option rows leave five rows,
  // shared in rounds: question, recommendation, context, question, recommendation.
  expect(textsOf(seen, NAME.question).map(found => found.props.maxLines)).toEqual([2])
  expect(textsOf(seen, `Recommendation: ${NAME.recommendation}`).map(found => found.props.maxLines)).toEqual([2])
  expect(textsOf(seen, NAME.context).map(found => found.props.maxLines)).toEqual([1])

  for (const [index, option] of NAME.options.entries()) {
    const answer = button(seen, `answer-${name.id}-${index}`)

    expect(answer?.props).toMatchObject({ label: option.label, hotkey: String(index + 1), plain: true })
    expect(textsOf(seen, option.description)).toHaveLength(1)
  }
  expect(button(seen, `done-${name.id}`)?.props).toMatchObject({ label: 'Done', hotkey: '0', plain: true })
  expect(textsOf(seen, TOOL_HINT)).toHaveLength(1)
  expect(showsAnywhere(seen, COLOUR.question)).toBe(false)
})

test('a press of tab-<id> of the second decision shows its question, and its tab is the inverse one', async ($, on) => {
  await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))

  await $.command.run(LIST)
  await press($, `tab-${colour.id}`)
  const seen = await look($)

  expect(inverseTabs(seen)).toEqual([`tab-${colour.id}`])
  expect(textsOf(seen, COLOUR.question)).toHaveLength(1)
  expect(textsOf(seen, 'Pick a colour · asked just now, by the model')).toHaveLength(1)
  expect(showsAnywhere(seen, NAME.question)).toBe(false)

  // The answer Buttons are those of the selected decision.
  expect(keys(seen)).toEqual([`tab-${name.id}`, `tab-${colour.id}`, `answer-${colour.id}-0`, `done-${colour.id}`])
  expect(button(seen, `answer-${colour.id}-0`)?.props).toMatchObject({ label: 'Accent', hotkey: '1' })
})

test("a press of answer-<id>-1 raises prompt.fill with the text of fillText and mode: 'append', and the band shows the collapsed text. When the prompt box does not take the answer, the toast shows and the tabs stay", async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))

  await $.command.run(LIST)

  // The prompt box does not take the first answer.
  records.rejectNext('prompt.fill')
  await press($, `answer-${name.id}-1`)

  expect(records.toasts).toEqual(['The prompt box did not take the answer.'])
  expect(keys(await look($))).toContain(`tab-${colour.id}`)

  await press($, `answer-${name.id}-1`)

  expect(records.fills).toEqual([{ text: `Decision ${name.id} (Pick a name): decisions-pane`, mode: 'append' }])
  expect(records.toasts).toHaveLength(1)

  const collapsed = await band($)

  expect(collapsed.text).toBe(terminalBand(2))
  expect(collapsed.buttons).toEqual([])

  // An answer only fills the prompt box: each decision stays open.
  expect(records.deletes).toEqual([])
})

test('a press of done-<id> removes the store key, and the other decision shows. After the last done, a new decision shows the collapsed band', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))

  await $.command.run(LIST)
  await press($, `done-${name.id}`)

  expect(records.deletes.map(removal => removal.key)).toEqual([`decision:${name.id}`])
  expect(Object.keys(records.stored())).toEqual([`decision:${colour.id}`])

  const left = await look($)

  expect(keys(left)).toEqual([`tab-${colour.id}`, `answer-${colour.id}-0`, `done-${colour.id}`])
  expect(inverseTabs(left)).toEqual([`tab-${colour.id}`])
  expect(textsOf(left, COLOUR.question)).toHaveLength(1)

  await press($, `done-${colour.id}`)

  expect(records.stored()).toEqual({})

  answered(await open($, NAME))
  const later = await band($)

  expect(later.text).toBe(terminalBand(1))
  expect(later.buttons).toEqual([])
})

test('during an AskUserQuestion dialog, the tab of the question shows its options as Texts, no answer Button, and the dialog hint', async ($, on) => {
  const asked = dialog(on)
  await start($, on)
  answered(await open($, NAME))
  const call = ask($)
  await asked.reached

  await $.command.run(LIST)
  const [first] = QUESTIONS
  const before = await look($)
  const tab = before.buttons.find(found => found.props.label === first?.header)

  expect(before.buttons.filter(found => found.key?.startsWith('tab-'))).toHaveLength(1 + QUESTIONS.length)
  expect(tab?.key).toMatch(/^tab-/)

  await press($, tab?.key ?? 'no tab of the question')
  const seen = await look($)

  expect(inverseTabs(seen)).toEqual([tab?.key])
  expect(textsOf(seen, `${first?.header} · asked just now, in a question dialog`)).toHaveLength(1)
  expect(textsOf(seen, first?.question ?? '')).toHaveLength(1)

  for (const option of first?.options ?? []) {
    expect(textsOf(seen, option.label)).toHaveLength(1)
  }
  expect(keys(seen).filter(key => !key?.startsWith('tab-'))).toEqual([])
  expect(textsOf(seen, ASK_HINT)).toHaveLength(1)
  expect(textsOf(seen, TOOL_HINT)).toEqual([])

  asked.end({ result: 'Memory' } as unknown as ToolCallResult)
  await call
})

test('with NAME and COLOUR open, maxRows: 9, and bodyColumns: 20, each tab shows Pick …. The question Text has maxLines 1, and the Recommendation: Text has maxLines 1. No Text shows the context of NAME', async ($, on) => {
  await start($, on)
  answered(await open($, NAME))
  answered(await open($, COLOUR))

  await $.command.run(LIST)
  const seen = await look($, { maxRows: 9, bodyColumns: 20 })
  const tabs = seen.buttons.filter(found => found.key?.startsWith('tab-'))

  expect(tabs.map(found => found.text)).toEqual([' Pick … ', ' Pick … '])
  expect(tabs.map(found => found.props.label)).toEqual([NAME.title, COLOUR.title])
  expect(textsOf(seen, NAME.question).map(found => found.props.maxLines)).toEqual([1])
  expect(textsOf(seen, `Recommendation: ${NAME.recommendation}`).map(found => found.props.maxLines)).toEqual([1])
  expect(showsAnywhere(seen, NAME.context)).toBe(false)
})

test('after /circle-back list, a terminal band with isCollapsed: false shows the tab-<id> Buttons. The desktop band shows the count and Open only. A terminal band with isCollapsed: true shows the text of the collapsed band, with no Button', async ($, on) => {
  await start($, on)
  const name = answered(await open($, NAME))
  const colour = answered(await open($, COLOUR))

  await $.command.run(LIST)

  const expanded = await band($, { isCollapsed: false })

  expect(expanded.buttons.map(found => found.key).filter(key => key?.startsWith('tab-'))).toEqual([
    `tab-${name.id}`,
    `tab-${colour.id}`,
  ])

  const desktop = await band($, {}, 'desktop')

  expect(desktop.text).toBe('⟲ 2 to circle back on')
  expect(desktop.buttons.map(found => found.key)).toEqual(['open'])

  const collapsed = await band($, { isCollapsed: true })

  expect(collapsed.text).toBe(terminalBand(2))
  expect(collapsed.buttons).toEqual([])
})

/** A tool decision with ten options. Only the tenth has a description. No label is in another label. */
const TEN = {
  title: 'Pick a shade',
  question: 'Which shade does the border take?',
  options: [
    { label: 'amber' },
    { label: 'beige' },
    { label: 'coral' },
    { label: 'denim' },
    { label: 'ebony' },
    { label: 'fawn' },
    { label: 'green' },
    { label: 'hazel' },
    { label: 'ivory' },
    { label: 'jade', description: 'The tenth shade' },
  ],
}

/** The toast of a press of `done-<id>` when `store.delete` rejects: the prefix and an error. */
const CLOSE_FAILED = /^circle-back could not close the decision: \S/

/** The error of a rejected press as a string, or undefined when the press resolved. */
function rejection(pressed: Promise<unknown>): Promise<string | undefined> {
  return pressed.then(
    () => undefined,
    (error: unknown) => String(error),
  )
}

test('a tool decision with 10 options: the band draws the answer Buttons of the first 9 options only, with the hotkeys 1 to 9, then done-<id>. No Text shows the label or the description of the tenth option', async ($, on) => {
  await start($, on)
  const ten = answered(await open($, TEN))

  await $.command.run(LIST)
  const seen = await look($, { maxRows: 20 })
  const answers = seen.buttons.filter(found => found.key?.startsWith('answer-'))

  expect(keys(seen)).toEqual([
    `tab-${ten.id}`,
    ...TEN.options.slice(0, 9).map((_, index) => `answer-${ten.id}-${index}`),
    `done-${ten.id}`,
  ])
  expect(answers.map(found => found.props.hotkey)).toEqual(['1', '2', '3', '4', '5', '6', '7', '8', '9'])
  expect(answers.map(found => found.props.label)).toEqual(TEN.options.slice(0, 9).map(option => option.label))
  expect(showsAnywhere(seen, 'jade')).toBe(false)
  expect(showsAnywhere(seen, 'The tenth shade')).toBe(false)
  expect(button(seen, `done-${ten.id}`)?.props).toMatchObject({ label: 'Done', hotkey: '0' })
})

test('stepId goes around at each end: next from the last id gives the first, previous from the first gives the last, and an unknown or no id counts as the first', () => {
  const ids = ['a', 'b', 'c']

  expect(stepId(ids, 'a', 1)).toBe('b')
  expect(stepId(ids, 'b', -1)).toBe('a')
  expect(stepId(ids, 'c', 1)).toBe('a')
  expect(stepId(ids, 'a', -1)).toBe('c')
  expect(stepId(ids, 'x', 1)).toBe('b')
  expect(stepId(ids, 'x', -1)).toBe('c')
  expect(stepId(ids, undefined, 1)).toBe('b')
  expect(stepId(ids, undefined, -1)).toBe('c')
  expect(stepId(['a'], 'a', 1)).toBe('a')
  expect(stepId(['a'], 'a', -1)).toBe('a')
  expect(stepId([], 'a', 1)).toBeUndefined()
})

test('when store.delete rejects, a press of done-<id> in the band resolves and raises ui.toast with circle-back could not close the decision: . The store keeps the key, and the band stays expanded with the tab and done-<id>', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, NAME))

  await $.command.run(LIST)
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })

  records.rejectNext('store.delete')
  const pressed = await rejection(ui.press({ key: `done-${name.id}` }))
  await ui.unmount()

  expect(pressed).toBeUndefined()
  expect(records.toasts).toHaveLength(1)
  expect(records.toasts[0]).toMatch(CLOSE_FAILED)
  expect(Object.keys(records.stored())).toEqual([`decision:${name.id}`])
  expect(records.closes).toEqual([])

  const after = await look($)

  expect(keys(after)).toEqual([`tab-${name.id}`, `answer-${name.id}-0`, `answer-${name.id}-1`, `done-${name.id}`])
  expect(inverseTabs(after)).toEqual([`tab-${name.id}`])
})

/** The dim hint of the last row for a decision of another project. */
const OTHER_HINT = 'answer in that project · ctrl+x n/p tab · ctrl+x c close'

/** One stored decision of `ROOT` and two of `OTHER_ROOT`. The store lists the other project first. */
const MIXED = {
  'decision:dother': stored('dother', OTHER_ROOT),
  'decision:dother2': stored('dother2', OTHER_ROOT),
  'decision:dmine': stored('dmine', ROOT),
}

/** The keys of the tab Buttons, in document order. */
function tabKeys(seen: Seen): (string | undefined)[] {
  return keys(seen).filter(key => key?.startsWith('tab-'))
}

test('with one decision of ROOT and two of OTHER_ROOT, the terminal band shows ⟲ 1 to circle back on · 2 in other projects · ctrl+x c. With the two of OTHER_ROOT only, it shows ⟲ 2 in other projects · ctrl+x c, and the desktop band shows what the engine draws', async ($, on) => {
  engineDraws(on)
  await start($, on, { store: MIXED })

  const both = await band($)

  expect(both.text).toBe('⟲ 1 to circle back on · 2 in other projects · ctrl+x c')
  expect(both.buttons).toEqual([])

  // The model closes the decision of the project: only this project counts as pending.
  expect(answered(await close($, 'dmine'))).toEqual({ id: 'dmine', pending: 0 })

  const others = await band($)

  expect(others.text).toBe('⟲ 2 in other projects · ctrl+x c')
  expect(others.buttons).toEqual([])
  expect((await band($, {}, 'desktop')).text).toBe('engine')
})

test('after /circle-back list, the band shows three tabs, and the last two start with other: . A press of the tab of dother shows its question and in /work/other, each option as a Text, the read-only hint, and no answer- or done- Button. decision_close of dother is denied, and the store keeps the key', async ($, on) => {
  const records = await start($, on, { store: MIXED })

  await $.command.run(LIST)
  const before = await look($)
  const tabs = before.buttons.filter(found => found.key?.startsWith('tab-'))

  expect(tabs.map(found => found.key)).toEqual(['tab-dmine', 'tab-dother', 'tab-dother2'])
  expect(tabs.map(found => found.props.label)).toEqual([
    'Stored dmine',
    'other: Stored dother',
    'other: Stored dother2',
  ])
  expect(tabs.slice(1).map(found => found.text.trim().startsWith('other: '))).toEqual([true, true])
  expect(markedTabs(before, 'dimColor')).toEqual(['tab-dother', 'tab-dother2'])

  await press($, 'tab-dother')
  const seen = await look($)

  expect(inverseTabs(seen)).toEqual(['tab-dother'])
  expect(textsOf(seen, 'Stored dother · asked 1 h ago, in /work/other')).toHaveLength(1)
  expect(textsOf(seen, 'Which way for dother?')).toHaveLength(1)

  for (const label of ['Yes', 'No']) {
    expect(textsOf(seen, label)).toHaveLength(1)
  }
  expect(keys(seen).filter(key => !key?.startsWith('tab-'))).toEqual([])
  expect(textsOf(seen, OTHER_HINT)).toHaveLength(1)
  expect(textsOf(seen, TOOL_HINT)).toEqual([])

  refused(await close($, 'dother'))
  expect(Object.keys(records.stored())).toContain('decision:dother')
  expect(records.deletes).toEqual([])
})

test('after drop of one key of OTHER_ROOT, a second /circle-back list shows two tabs, and the answer counts one other project decision', async ($, on) => {
  const records = await start($, on, { store: MIXED })

  expect((await $.command.run(LIST)).text).toBe('⟲ 1 to circle back on · 2 in other projects')
  expect(tabKeys(await look($))).toEqual(['tab-dmine', 'tab-dother', 'tab-dother2'])

  // The session of the other project closes dother2.
  records.drop('decision:dother2')

  expect((await $.command.run(LIST)).text).toBe('⟲ 1 to circle back on · 1 in other projects')
  expect(tabKeys(await look($))).toEqual(['tab-dmine', 'tab-dother'])
})

/** A stored tool decision of another project with no `project` field. */
function withoutProject(id: string): Record<string, unknown> {
  const value = stored(id, OTHER_ROOT)

  delete value.project

  return value
}

/** The toast of `/circle-back` when its load fails: the prefix and an error. */
const OPEN_FAILED = /^circle-back could not open its pane: \S/

test('a stored value of another project with no project field is not counted: the band and /circle-back list count one other project decision, and no tab shows it', async ($, on) => {
  await start($, on, {
    store: {
      'decision:dbare': withoutProject('dbare'),
      'decision:dmine': stored('dmine', ROOT),
      'decision:dother': stored('dother', OTHER_ROOT),
    },
  })

  expect((await band($)).text).toBe('⟲ 1 to circle back on · 1 in other projects · ctrl+x c')
  expect((await $.command.run(LIST)).text).toBe('⟲ 1 to circle back on · 1 in other projects')

  const seen = await look($)

  expect(tabKeys(seen)).toEqual(['tab-dmine', 'tab-dother'])
  expect(showsAnywhere(seen, 'Stored dbare')).toBe(false)
})

test('with decisions of two other projects, their tabs come after the tab of this project, grouped and ordered by project', async ($, on) => {
  await start($, on, {
    store: {
      'decision:dz1': stored('dz1', '/work/zeta'),
      'decision:dmine': stored('dmine', ROOT),
      'decision:do1': stored('do1', OTHER_ROOT),
      'decision:dz2': stored('dz2', '/work/zeta'),
      'decision:do2': stored('do2', OTHER_ROOT),
    },
  })

  expect((await band($)).text).toBe('⟲ 1 to circle back on · 4 in other projects · ctrl+x c')

  await $.command.run(LIST)
  const tabs = (await look($)).buttons.filter(found => found.key?.startsWith('tab-'))

  expect(tabs.map(found => found.key)).toEqual(['tab-dmine', 'tab-do1', 'tab-do2', 'tab-dz1', 'tab-dz2'])
  expect(tabs.map(found => found.props.label)).toEqual([
    'Stored dmine',
    'other: Stored do1',
    'other: Stored do2',
    'zeta: Stored dz1',
    'zeta: Stored dz2',
  ])
})

test('with the band expanded, decision_close of the last decision of this project, while another project has one, keeps the band expanded on the tab of the other project, and raises ui.close of the pane', async ($, on) => {
  const records = await start($, on, {
    store: { 'decision:dmine': stored('dmine', ROOT), 'decision:dother': stored('dother', OTHER_ROOT) },
  })

  await $.command.run(LIST)

  expect(answered(await close($, 'dmine'))).toEqual({ id: 'dmine', pending: 0 })
  expect(records.closes).toEqual([PANE_ID])

  const seen = await look($)

  expect(tabKeys(seen)).toEqual(['tab-dother'])
  expect(inverseTabs(seen)).toEqual(['tab-dother'])
  expect(textsOf(seen, OTHER_HINT)).toHaveLength(1)
})

test('on the terminal, with decisions of other projects only, /circle-back answers ⟲ 2 in other projects and expands the band to their tabs', async ($, on) => {
  const records = await start($, on, {
    store: { 'decision:dother': stored('dother', OTHER_ROOT), 'decision:dother2': stored('dother2', OTHER_ROOT) },
  })

  expect((await $.command.run(TYPED)).text).toBe('⟲ 2 in other projects')
  expect(tabKeys(await look($))).toEqual(['tab-dother', 'tab-dother2'])
  expect(records.opens).toEqual([])
})

test('on the desktop, with a decision of this project and one of another project, /circle-back answers ⟲ 1 to circle back on and opens the pane, and the desktop band shows ⟲ 1 to circle back on and Open', async ($, on) => {
  const records = await start($, on, {
    surfaces: ['desktop'],
    store: { 'decision:dmine': stored('dmine', ROOT), 'decision:dother': stored('dother', OTHER_ROOT) },
  })

  expect((await $.command.run(TYPED)).text).toBe('⟲ 1 to circle back on')
  expect(records.opens).toHaveLength(1)

  const desktop = await band($, {}, 'desktop')

  expect(desktop.text).toBe('⟲ 1 to circle back on')
  expect(desktop.buttons.map(found => found.key)).toEqual(['open'])
})

test('on the terminal, with decisions of other projects only, when the store read of /circle-back rejects, the answer is circle-back could not open its pane. and a toast shows', async ($, on) => {
  const records = await start($, on, {
    store: { 'decision:dother': stored('dother', OTHER_ROOT), 'decision:dother2': stored('dother2', OTHER_ROOT) },
  })

  records.rejectNext('store.keys')

  expect((await $.command.run(TYPED)).text).toBe('circle-back could not open its pane.')
  expect(records.toasts).toHaveLength(1)
  expect(records.toasts[0]).toMatch(OPEN_FAILED)
})
