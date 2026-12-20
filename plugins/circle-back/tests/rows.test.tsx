import { expect, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import { CLOSE, ENGINE, NAME, OPEN, answered, engineDraws, open, shownOf, start } from './setup'

/** The surfaces that draw the same row. */
const SURFACES = ['terminal', 'desktop'] as const

/** What the props of a row hold when no case changes them: a call that ended with no error, drawn short. */
const ROW = { tool_use_id: 'toolu_1', isRunning: false, isErrored: false, isInterrupted: false }

/** Mounts the transcript row of one call of `tool` with `input` on `surface`, and reads what it drew. */
async function row(
  $: Engine,
  tool: string,
  input: unknown,
  surface: 'terminal' | 'desktop' = 'terminal',
  props: { isExpanded?: boolean; isErrored?: boolean; isInterrupted?: boolean } = {},
): Promise<{ shown: string[]; wrap: unknown }> {
  const ui = await $.ui.mount({
    plugin: 'circle-back',
    surface,
    component: 'ToolUse',
    props: { ...ROW, tool, input, ...props },
  })
  const drawn = await ui.drawn()
  const [first] = await ui.findAll({ type: 'Text' })
  await ui.unmount()

  return { shown: shownOf(drawn), wrap: first?.props.wrap }
}

test('on the terminal and on the desktop, a ToolUse row of decision_open with the input NAME shows ⟲ Circle back · opened: Pick a name as one Text with wrap truncate-end. With the input {} or a title that is not a string, it shows ⟲ Circle back · opened a decision. A title of 50 characters shows its first 39 characters, and at most 40', async ($, on) => {
  engineDraws(on)
  await start($, on)
  // The tool.call hook of the mod answers the call before the row draws.
  answered(await open($, NAME))
  const long = `${'a'.repeat(39)}${'b'.repeat(11)}`
  const prefix = '⟲ Circle back · opened: '

  for (const surface of SURFACES) {
    const named = await row($, OPEN, NAME, surface)

    expect(named.shown).toEqual([`${prefix}Pick a name`])
    expect(named.wrap).toBe('truncate-end')
    expect((await row($, OPEN, {}, surface)).shown).toEqual(['⟲ Circle back · opened a decision'])
    expect((await row($, OPEN, { ...NAME, title: 7 }, surface)).shown).toEqual(['⟲ Circle back · opened a decision'])

    const cut = await row($, OPEN, { ...NAME, title: long }, surface)
    const [text = ''] = cut.shown

    expect(cut.shown).toHaveLength(1)
    expect(text.startsWith(`${prefix}${'a'.repeat(39)}`)).toBe(true)
    expect(text.length - prefix.length).toBeLessThanOrEqual(40)
    expect(text).not.toContain('bb')
  }
})

test('on the terminal and on the desktop, a ToolUse row of decision_close with the answer Yes shows ⟲ Circle back · closed: Yes as one Text with wrap truncate-end. With no answer, or an answer that is not a string, it shows ⟲ Circle back · closed a decision', async ($, on) => {
  engineDraws(on)
  await start($, on)
  const { id } = answered(await open($, NAME))

  for (const surface of SURFACES) {
    const closed = await row($, CLOSE, { id, answer: 'Yes' }, surface)

    expect(closed.shown).toEqual(['⟲ Circle back · closed: Yes'])
    expect(closed.wrap).toBe('truncate-end')
    expect((await row($, CLOSE, { id }, surface)).shown).toEqual(['⟲ Circle back · closed a decision'])
    expect((await row($, CLOSE, { id, answer: 3 }, surface)).shown).toEqual(['⟲ Circle back · closed a decision'])
  }
})

test('with isExpanded: true, with isErrored: true, and with isInterrupted: true, a row of decision_open or decision_close shows engine. A row of the tool Bash shows engine', async ($, on) => {
  engineDraws(on)
  await start($, on)
  const { id } = answered(await open($, NAME))
  const answer = { id, answer: 'Yes' }

  for (const surface of SURFACES) {
    expect((await row($, OPEN, NAME, surface, { isExpanded: true })).shown).toEqual([ENGINE])
    expect((await row($, OPEN, NAME, surface, { isErrored: true })).shown).toEqual([ENGINE])
    expect((await row($, OPEN, NAME, surface, { isInterrupted: true })).shown).toEqual([ENGINE])
    expect((await row($, CLOSE, answer, surface, { isExpanded: true })).shown).toEqual([ENGINE])
    expect((await row($, CLOSE, answer, surface, { isErrored: true })).shown).toEqual([ENGINE])
    expect((await row($, CLOSE, answer, surface, { isInterrupted: true })).shown).toEqual([ENGINE])
    expect((await row($, 'Bash', { command: 'ls', title: NAME.title }, surface)).shown).toEqual([ENGINE])
  }
  // The short row still draws when isExpanded and isInterrupted are false, so the checks above fail for the right reason.
  expect((await row($, OPEN, NAME, 'terminal', { isExpanded: false })).shown).toEqual(['⟲ Circle back · opened: Pick a name'])
  expect((await row($, CLOSE, answer, 'terminal', { isInterrupted: false })).shown).toEqual(['⟲ Circle back · closed: Yes'])
})

test('on the terminal and on the desktop, a line break in the title of decision_open or in the answer of decision_close gives one row: each run of line breaks shows as one space, and the row text holds no line break', async ($, on) => {
  engineDraws(on)
  await start($, on)
  const { id } = answered(await open($, NAME))
  const cases = [
    { tool: OPEN, input: { ...NAME, title: 'Pick\na name' }, text: '⟲ Circle back · opened: Pick a name' },
    { tool: OPEN, input: { ...NAME, title: 'Pick\r\n\na name' }, text: '⟲ Circle back · opened: Pick a name' },
    { tool: CLOSE, input: { id, answer: 'Yes,\nport 8080' }, text: '⟲ Circle back · closed: Yes, port 8080' },
    { tool: CLOSE, input: { id, answer: 'Yes,\n\n\nport 8080' }, text: '⟲ Circle back · closed: Yes, port 8080' },
  ]

  for (const surface of SURFACES) {
    for (const { tool, input, text } of cases) {
      const { shown } = await row($, tool, input, surface)

      expect(shown).toHaveLength(1)
      expect(shown.join('')).not.toMatch(/[\r\n]/)
      expect(shown).toEqual([text])
    }
  }
})
