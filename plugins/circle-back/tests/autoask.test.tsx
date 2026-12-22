import type { ToolCallResult } from 'claude-code'
import { expect, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import {
  COLOUR,
  LIST,
  NAME,
  QUESTIONS,
  TYPED,
  answered,
  band,
  close,
  dialog,
  open,
  pause,
  sessionEnds,
  start,
  turnEnds,
  until,
} from './setup'

/** The first text of the toast when the request to the model does not enter. */
const NOT_SENT = 'circle-back could not send the request: '

/** A third decision, for the cases that open one more decision after the first part. */
const PORT = {
  title: 'Pick a port',
  question: 'Which port does the server take?',
  options: [{ label: '8080' }, { label: '443' }],
}

/** What the dialog answers when the user presses Esc: the decision stays open. */
const DISMISSED = {
  result: 'The user dismissed the dialog.',
  text: 'The user dismissed the dialog.',
  isError: true,
} as unknown as ToolCallResult

/** The keys of the tab Buttons that the terminal band shows now, sorted. */
async function tabKeys($: Engine): Promise<(string | undefined)[]> {
  return (await band($)).buttons
    .map(found => found.key)
    .filter(key => key?.startsWith('tab-'))
    .sort()
}

/** Whether `text` holds the decision id `id` as a whole word: an id can start with another id. */
function holdsId(text: string, id: string): boolean {
  return new RegExp(`\\b${id}\\b`).test(text)
}

/** One minute: each case moves the clock on before a later open, so the ids of the two parts differ. */
const MINUTE = 60_000

test('auto-ask: after an open with blocking: true, turn.complete with reason answer raises one prompt.submit that names the id and the question of the decision. A second turn.complete raises no second prompt.submit', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, { ...NAME, blocking: true }))

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit at the turn end')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, name.id)).toBe(true)
  expect(text).toContain(NAME.question)
  expect(text).toContain('AskUserQuestion')
  expect(records.toasts).toEqual([])

  // The request can enter after a queued prompt that closed the decision.
  const lines = text.split('\n')
  const asks = lines.findIndex(line => line.startsWith('Ask the user'))

  expect(lines[asks + 1]).toBe('Skip each decision of the list that is already closed.')

  await turnEnds($)
  await pause()

  expect(records.submits).toHaveLength(1)
})

test('auto-ask: with one blocking decision and one other decision open, the prompt.submit of turn.complete names the blocking decision, and not the id or the question of the other decision', async ($, on) => {
  const records = await start($, on)
  const colour = answered(await open($, COLOUR))
  const name = answered(await open($, { ...NAME, blocking: true }))

  // The user looks at the list in the turn. The list sends no request, so it
  // leaves the blocking decision to the turn end.
  await $.command.run(LIST)

  expect(await tabKeys($)).toEqual([`tab-${colour.id}`, `tab-${name.id}`].sort())

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit at the turn end')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, name.id)).toBe(true)
  expect(text).toContain(NAME.question)
  expect(holdsId(text, colour.id)).toBe(false)
  expect(text).not.toContain(COLOUR.question)

  // The request goes to the model, so the band collapses to its count, as at /circle-back.
  const seen = await band($)

  expect(seen.text).toBe('⟲ 2 to circle back on (1 blocking) · ctrl+x c')
  expect(seen.buttons).toEqual([])
})

test('auto-ask: with only a decision that is not blocking open, turn.complete raises no prompt.submit', async ($, on) => {
  const records = await start($, on)
  const colour = answered(await open($, COLOUR))

  await turnEnds($)
  await pause()
  await turnEnds($)
  await pause()

  expect(records.submits).toEqual([])

  // The control: the hook runs, so the empty list above is not a hook that never runs.
  await records.clock.advance(MINUTE)
  const port = answered(await open($, { ...PORT, blocking: true }))

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit for the blocking control decision')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, port.id)).toBe(true)
  expect(holdsId(text, colour.id)).toBe(false)
  expect(text).not.toContain(COLOUR.question)
})

test('auto-ask: turn.complete with an agentId, and with the reasons aborted, error, and refusal, raises no prompt.submit. A later turn.complete with reason answer raises one', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, { ...NAME, blocking: true }))

  const ends: { what: string; fields: Record<string, unknown> }[] = [
    { what: 'a subagent turn', fields: { agentId: 'agent-1' } },
    { what: 'an aborted turn', fields: { reason: 'aborted', isAborted: true } },
    { what: 'a turn of an API error', fields: { reason: 'error' } },
    { what: 'a refused turn', fields: { reason: 'refusal', refusal: { category: null, explanation: null } } },
  ]

  for (const { what, fields } of ends) {
    await turnEnds($, fields)
    await pause()

    expect({ what, submits: records.submits }).toEqual({ what, submits: [] })
  }

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit at the end of a main-loop answer')
  await pause()

  expect(records.submits).toHaveLength(1)
  expect(holdsId(records.submits[0] ?? '', name.id)).toBe(true)
})

test('auto-ask: after a call of AskUserQuestion by the model with the question of the blocking decision, turn.complete raises no prompt.submit', async ($, on) => {
  const asked = dialog(on)
  const records = await start($, on)
  answered(await open($, { ...NAME, blocking: true }))

  // The model asks the decision itself in its turn, and the user dismisses
  // the dialog: the decision stays open, and the model asked it once.
  const call = $.tool.call({
    tool: 'AskUserQuestion',
    questions: [
      {
        question: NAME.question,
        header: 'Name',
        options: NAME.options,
        multiSelect: false,
      },
    ],
  })
  await asked.reached
  asked.end(DISMISSED)
  await call

  await turnEnds($)
  await pause()

  expect(records.submits).toEqual([])

  // The control: a dialog of other questions leaves a new blocking decision
  // to the request at the turn end.
  await records.clock.advance(MINUTE)
  const port = answered(await open($, { ...PORT, blocking: true }))
  const other = $.tool.call({ tool: 'AskUserQuestion', questions: QUESTIONS })

  await until(() => asked.runs() === 2, 'the second call of the dialog')
  asked.end(DISMISSED)
  await other

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit for the blocking control decision')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, port.id)).toBe(true)
  expect(text).not.toContain(NAME.question)
})

test('auto-ask: with text in the prompt box, turn.complete raises no prompt.submit. With an empty prompt box, the next turn.complete raises one', async ($, on) => {
  const records = await start($, on, { draft: 'Use the' })
  const name = answered(await open($, { ...NAME, blocking: true }))

  await turnEnds($)
  await pause()

  expect(records.submits).toEqual([])

  // A box of white space only holds no text of the user.
  records.setDraft(' \n\t')
  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit with an empty prompt box')
  await pause()

  expect(records.submits).toHaveLength(1)
  expect(holdsId(records.submits[0] ?? '', name.id)).toBe(true)
})

test('auto-ask: after session.end with the reason clear, turn.complete raises no prompt.submit for the blocking decision that the session held', async ($, on) => {
  const records = await start($, on)
  answered(await open($, { ...NAME, blocking: true }))

  await sessionEnds($, 'clear')
  await turnEnds($)
  await pause()

  expect(records.submits).toEqual([])

  // The control: a blocking decision of the next session gets its request,
  // and the request does not name the decision of the ended session.
  await records.clock.advance(MINUTE)
  const port = answered(await open($, { ...PORT, blocking: true }))

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit for the blocking decision of the next session')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, port.id)).toBe(true)
  expect(text).not.toContain(NAME.question)
})

test('auto-ask: after decision_close of the blocking decision, turn.complete raises no prompt.submit', async ($, on) => {
  const records = await start($, on)
  const name = answered(await open($, { ...NAME, blocking: true }))

  answered(await close($, name.id))
  await turnEnds($)
  await pause()

  expect(records.submits).toEqual([])

  // The control: a blocking decision opened after the close gets its request,
  // and the request does not name the closed decision.
  await records.clock.advance(MINUTE)
  const port = answered(await open($, { ...PORT, blocking: true }))

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit for the blocking decision opened after the close')
  await pause()

  const [text = ''] = records.submits

  expect(records.submits).toHaveLength(1)
  expect(holdsId(text, port.id)).toBe(true)
  expect(text).not.toContain(NAME.question)
})

test('auto-ask: with a blocking decision opened after a decision that is not blocking, the prompt.submit of /circle-back names the blocking decision first. A turn.complete after it raises no second prompt.submit', async ($, on) => {
  const records = await start($, on)
  const colour = answered(await open($, COLOUR))
  const name = answered(await open($, { ...NAME, blocking: true }))

  await $.command.run(TYPED)
  await until(() => records.submits.length === 1, 'prompt.submit of /circle-back')
  await pause()

  const [text = ''] = records.submits
  const blockingAt = text.indexOf(NAME.question)
  const otherAt = text.indexOf(COLOUR.question)

  // /circle-back asks both kinds.
  expect(holdsId(text, name.id)).toBe(true)
  expect(holdsId(text, colour.id)).toBe(true)
  expect({ blockingAt: blockingAt >= 0, otherAt: otherAt >= 0 }).toEqual({ blockingAt: true, otherAt: true })
  expect(blockingAt).toBeLessThan(otherAt)

  await turnEnds($)
  await pause()

  expect(records.submits).toHaveLength(1)

  // The control: the hook runs, so a new blocking decision gets a request of
  // its own, which names neither decision that /circle-back asked.
  await records.clock.advance(MINUTE)
  const port = answered(await open($, { ...PORT, blocking: true }))

  await turnEnds($)
  await until(() => records.submits.length === 2, 'prompt.submit for the blocking decision opened after /circle-back')
  await pause()

  const [, later = ''] = records.submits

  expect(records.submits).toHaveLength(2)
  expect(holdsId(later, port.id)).toBe(true)
  expect(later).not.toContain(NAME.question)
  expect(later).not.toContain(COLOUR.question)
})

test('auto-ask: in a desktop session, turn.complete raises one prompt.submit for a blocking decision, and no ui.open', async ($, on) => {
  const records = await start($, on, { surfaces: ['desktop'] })
  const name = answered(await open($, { ...NAME, blocking: true }))

  await turnEnds($)
  await until(() => records.submits.length === 1, 'prompt.submit at the turn end on the desktop')
  await pause()

  expect(records.submits).toHaveLength(1)
  expect(holdsId(records.submits[0] ?? '', name.id)).toBe(true)
  expect(records.opens).toEqual([])
  expect(records.toasts).toEqual([])
})

test('auto-ask: turn.complete resolves to the text of the engine. When prompt.submit answers { drop: busy }, a toast starts with circle-back could not send the request: , and a second turn.complete raises no second prompt.submit', async ($, on) => {
  const records = await start($, on, { submitDrop: 'busy' })
  answered(await open($, { ...NAME, blocking: true }))

  const ended = await turnEnds($, { answer: 'The plan is ready.' })

  expect(ended.text).toBe('The plan is ready.')
  // The hook does not wait for the request: it leaves from a timer after the
  // turn ended. A hook that waits for its own submit can hang the engine.
  expect(records.submits).toEqual([])

  await until(() => records.toasts.length === 1, 'toast for the dropped request')

  expect(records.toasts[0]?.startsWith(NOT_SENT)).toBe(true)
  expect(records.toasts[0]).toContain('busy')
  expect(records.submits).toHaveLength(1)

  expect((await turnEnds($)).text).toBe('Done.')
  await pause()

  expect(records.submits).toHaveLength(1)
  expect(records.toasts).toHaveLength(1)
})

// The prefix is not `auto-ask: `, so the Green count of Stage 3 does not include it.
test('auto-ask-error: when $.prompt.read rejects at a turn end with a blocking decision open, turn.complete resolves to the text of the engine, a toast starts with circle-back could not send the request: and holds the error, and no prompt.submit comes. When the prompt.submit of a later turn end rejects, a second toast starts with circle-back could not send the request: ', async ($, on) => {
  const records = await start($, on)
  answered(await open($, { ...NAME, blocking: true }))

  records.rejectNext('prompt.read')
  const ended = await turnEnds($, { answer: 'The plan is ready.' })

  expect(ended.text).toBe('The plan is ready.')

  await until(() => records.toasts.length === 1, 'toast for the rejected read of the prompt box')
  await pause()

  // The test kit gives a refused test hook as an error that names the event.
  expect(records.toasts[0]?.startsWith(NOT_SENT)).toBe(true)
  expect(records.toasts[0]).toContain('prompt.read')
  expect(records.toasts).toHaveLength(1)
  expect(records.submits).toEqual([])

  // A refused submit rejects before the test hook records it, so no submit
  // shows in the records. A rejection that nothing handles fails the file.
  await records.clock.advance(MINUTE)
  answered(await open($, { ...PORT, blocking: true }))
  records.rejectNext('prompt.submit')

  expect((await turnEnds($)).text).toBe('Done.')

  await until(() => records.toasts.length === 2, 'toast for the rejected request at the turn end')
  await pause()

  expect(records.toasts[1]?.startsWith(NOT_SENT)).toBe(true)
  expect(records.toasts[1]).toContain('prompt.submit')
  expect(records.toasts).toHaveLength(2)
  expect(records.submits).toEqual([])
})
