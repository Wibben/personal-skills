import { expect, test } from 'claude-code/testing'
import type { Engine, FoundElement } from 'claude-code/testing'
import {
  BAND,
  COLOUR,
  LIST,
  NAME,
  PANE,
  ROOT,
  answered,
  band,
  close,
  open,
  refused,
  sessionEnds,
  start,
  stored,
} from './setup'

/** The Texts that the expanded band draws on one terminal mount. */
async function bandTexts($: Engine): Promise<FoundElement[]> {
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  const texts = await ui.findAll({ type: 'Text' })
  await ui.unmount()

  return texts
}

/** The texts of the title rows of the band: each Text that starts with `<title> · `. */
function titleRows(texts: readonly FoundElement[], title: string): string[] {
  return texts.map(found => found.text).filter(text => text.startsWith(`${title} · `))
}

test('blocking: an open with blocking: true raises no store.set, returns pending: 1, and returns an id that starts with b. An open with no blocking, with blocking: false, or with blocking: "true" writes one store key each, with no blocking field', async ($, on) => {
  const records = await start($, on)

  const blocking = answered(await open($, { ...NAME, blocking: true }))

  expect(blocking.pending).toBe(1)
  expect(blocking.id).toStartWith('b')
  expect(records.sets).toEqual([])
  expect(records.stored()).toEqual({})

  const plain = answered(await open($, COLOUR))
  const no = answered(await open($, { ...COLOUR, title: 'Pick a no', blocking: false }))
  const text = answered(await open($, { ...COLOUR, title: 'Pick a text', blocking: 'true' }))

  expect([plain.pending, no.pending, text.pending]).toEqual([2, 3, 4])
  expect(records.sets.map(write => write.key)).toEqual([
    `decision:${plain.id}`,
    `decision:${no.id}`,
    `decision:${text.id}`,
  ])
  for (const write of records.sets) {
    expect({ key: write.key, hasBlocking: Object.keys(write.value as object).includes('blocking') }).toEqual({
      key: write.key,
      hasBlocking: false,
    })
  }
  expect(Object.keys(records.stored())).toHaveLength(3)
})

test('blocking: with one blocking decision and one other decision open, the terminal band shows ⟲ 2 to circle back on (1 blocking) · ctrl+x c, and /circle-back list answers ⟲ 2 to circle back on (1 blocking). After decision_close of the blocking decision, the band shows ⟲ 1 to circle back on · ctrl+x c', async ($, on) => {
  await start($, on)
  const blocking = answered(await open($, { ...NAME, blocking: true }))
  answered(await open($, COLOUR))

  expect((await band($)).text).toBe('⟲ 2 to circle back on (1 blocking) · ctrl+x c')
  expect((await $.command.run(LIST)).text).toBe('⟲ 2 to circle back on (1 blocking)')

  expect(answered(await close($, blocking.id))).toEqual({ id: blocking.id, pending: 1 })
  // The list expanded the band, so the collapsed text shows with isCollapsed.
  expect((await band($, { isCollapsed: true })).text).toBe('⟲ 1 to circle back on · ctrl+x c')
})

test('blocking: after /circle-back list, the title row of a blocking decision ends with by the model, blocking, and the title row of the other decision ends with by the model', async ($, on) => {
  await start($, on)
  answered(await open($, { ...NAME, blocking: true }))
  const colour = answered(await open($, COLOUR))

  await $.command.run(LIST)

  expect(titleRows(await bandTexts($), NAME.title)).toEqual([`${NAME.title} · asked just now, by the model, blocking`])

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: `tab-${colour.id}` })
  await ui.unmount()

  expect(titleRows(await bandTexts($), COLOUR.title)).toEqual([`${COLOUR.title} · asked just now, by the model`])
})

test('blocking: on the terminal and on the desktop, the mounted pane shows asked just now, by the model, blocking for a blocking decision', async ($, on) => {
  await start($, on)
  answered(await open($, { ...NAME, blocking: true }))
  answered(await open($, COLOUR))

  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    const rows = (await ui.findAll({ type: 'Text' }))
      .map(found => found.text)
      .filter(text => text.startsWith('asked just now'))
    await ui.unmount()

    // One row for the blocking decision, and one with no kind for COLOUR.
    expect({ surface, rows: rows.sort() }).toEqual({
      surface,
      rows: ['asked just now, by the model', 'asked just now, by the model, blocking'],
    })
  }
})

test('blocking: with one blocking decision and one stored decision, /circle-back list, which reads the store again, shows the tab of each. decision_close of the blocking decision then returns pending: 1 and raises no store.delete', async ($, on) => {
  const records = await start($, on, { store: { 'decision:dkept': stored('dkept', ROOT) } })
  const blocking = answered(await open($, { ...NAME, blocking: true }))

  expect(blocking.pending).toBe(2)

  await $.command.run(LIST)

  const { buttons } = await band($)

  expect(
    buttons
      .map(found => found.key)
      .filter(key => key?.startsWith('tab-'))
      .sort(),
  ).toEqual([`tab-${blocking.id}`, 'tab-dkept'].sort())

  expect(answered(await close($, blocking.id))).toEqual({ id: blocking.id, pending: 1 })
  expect(records.deletes).toEqual([])
  expect(Object.keys(records.stored())).toEqual(['decision:dkept'])
})

test('blocking: with one blocking decision and one other decision open, session.end with the reason clear leaves the band at ⟲ 1 to circle back on · ctrl+x c, the store keeps its one key, and decision_close of the blocking decision is denied', async ($, on) => {
  const records = await start($, on)
  const blocking = answered(await open($, { ...NAME, blocking: true }))
  const other = answered(await open($, COLOUR))

  await sessionEnds($, 'clear')

  expect((await band($)).text).toBe('⟲ 1 to circle back on · ctrl+x c')
  expect(Object.keys(records.stored())).toEqual([`decision:${other.id}`])
  expect(records.deletes).toEqual([])
  expect(refused(await close($, blocking.id))).toContain(`No open decision ${blocking.id}.`)

  // The hook acts for each reason, not for clear only.
  for (const reason of ['logout', 'other', 'prompt_input_exit', 'resume'] as const) {
    const fresh = answered(await open($, { ...NAME, blocking: true }))

    expect({ reason, text: (await band($)).text }).toEqual({
      reason,
      text: '⟲ 2 to circle back on (1 blocking) · ctrl+x c',
    })

    await sessionEnds($, reason)

    expect({ reason, text: (await band($)).text }).toEqual({ reason, text: '⟲ 1 to circle back on · ctrl+x c' })
    expect(refused(await close($, fresh.id))).toContain(`No open decision ${fresh.id}.`)
  }
  expect(Object.keys(records.stored())).toEqual([`decision:${other.id}`])
  expect(records.deletes).toEqual([])
})
