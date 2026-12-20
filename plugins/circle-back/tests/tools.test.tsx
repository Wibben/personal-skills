import { expect, test } from 'claude-code/testing'
import { NOW, OTHER_ROOT, ROOT, answered, close, open, refused, start, stored } from './setup'

const NAME = { title: 'Pick a name', question: 'Which name does the tool take?' }
const COLOUR = { title: 'Pick a colour', question: 'Which colour does the band take?' }

test('two opens at one clock time return different ids, with pending: 1 and pending: 2', async ($, on) => {
  const records = await start($, on)

  const first = answered(await open($, NAME))
  const second = answered(await open($, COLOUR))

  expect(records.clock.now()).toBe(NOW)
  expect(first.pending).toBe(1)
  expect(second.pending).toBe(2)
  expect(second.id).not.toBe(first.id)
})

test('an open writes one store key that starts with decision:, with ifVersion: 0', async ($, on) => {
  const records = await start($, on)
  const input = {
    ...NAME,
    context: 'The plugin needs a name before the first upload.',
    recommendation: 'circle-back',
    options: [{ label: 'circle-back', description: 'A buzzword' }, { label: 'decisions-pane' }],
  }

  const opened = answered(await open($, input))

  expect(records.sets).toHaveLength(1)
  const [write] = records.sets
  expect(write?.key).toStartWith('decision:')
  expect(write?.key).toBe(`decision:${opened.id}`)
  expect(write?.ifVersion).toBe(0)
  expect(write?.value).toMatchObject({
    ...input,
    v: 1,
    id: opened.id,
    askedAt: NOW,
    source: 'tool',
    project: ROOT,
  })
  expect(Object.keys(records.stored())).toEqual([`decision:${opened.id}`])
})

test('an open with no title is denied', async ($, on) => {
  const records = await start($, on)
  const reason = 'decision_open needs a title and a question.'

  expect(refused(await open($, { question: NAME.question }))).toContain(reason)
  expect(refused(await open($, { title: NAME.title }))).toContain(reason)
  expect(records.sets).toHaveLength(0)

  // The refused opens hold no place in the count.
  expect(answered(await open($, NAME)).pending).toBe(1)
})

test('a close returns pending one lower, and deletes the store key', async ($, on) => {
  const records = await start($, on)
  const first = answered(await open($, NAME))
  const second = answered(await open($, COLOUR))

  expect(answered(await close($, first.id))).toEqual({ id: first.id, pending: 1 })
  expect(records.deletes.map(removal => removal.key)).toEqual([`decision:${first.id}`])
  expect(Object.keys(records.stored())).toEqual([`decision:${second.id}`])

  expect(answered(await close($, second.id))).toEqual({ id: second.id, pending: 0 })
  expect(records.stored()).toEqual({})
})

test('a close of an unknown id is denied, and the text lists the open ids', async ($, on) => {
  const records = await start($, on)
  const first = answered(await open($, NAME))
  const second = answered(await open($, COLOUR))

  const reason = refused(await close($, 'nope'))

  expect(reason).toContain('No open decision nope. Open decisions: ')
  expect(reason).toContain(`${first.id} (${NAME.title})`)
  expect(reason).toContain(`${second.id} (${COLOUR.title})`)
  expect(records.deletes).toHaveLength(0)
  expect(Object.keys(records.stored())).toHaveLength(2)
})

test('with the store holding one decision of the project, one of another project, and one value with no v, the first open returns pending: 2', async ($, on) => {
  const { v: _, ...noVersion } = stored('dnov', ROOT)
  const store = {
    'decision:dkept': stored('dkept', ROOT),
    'decision:dother': stored('dother', OTHER_ROOT),
    'decision:dnov': noVersion,
  }
  const records = await start($, on, { store })

  const opened = answered(await open($, NAME))

  expect(opened.pending).toBe(2)
  expect(opened.id).not.toBe('dkept')
  expect(records.deletes).toHaveLength(0)
  expect(Object.keys(records.stored()).sort()).toEqual(
    [...Object.keys(store), `decision:${opened.id}`].sort(),
  )
})

test('when the first store.set answers isSet: false, the open writes a second key and returns its id', async ($, on) => {
  const records = await start($, on)
  records.failNextSet()

  const opened = answered(await open($, NAME))

  expect(records.sets).toHaveLength(2)
  const [lost, won] = records.sets
  expect(lost?.ifVersion).toBe(0)
  expect(won?.ifVersion).toBe(0)
  expect(won?.key).not.toBe(lost?.key)
  expect(won?.key).toBe(`decision:${opened.id}`)
  expect(opened.pending).toBe(1)
  expect(Object.keys(records.stored())).toEqual([`decision:${opened.id}`])
})

test('with no open decision, a close is denied with the text No open decision <id>. No decision is open.', async ($, on) => {
  const records = await start($, on)

  const reason = refused(await close($, 'nope'))

  expect(reason).toContain('No open decision nope. No decision is open.')
  expect(reason).not.toContain('Open decisions')

  // A decision that was open and is closed again leaves none open.
  const opened = answered(await open($, NAME))
  answered(await close($, opened.id))

  expect(refused(await close($, opened.id))).toContain(`No open decision ${opened.id}. No decision is open.`)
  expect(records.deletes).toHaveLength(1)
})

test('an open with a title or a question of spaces only is denied', async ($, on) => {
  const records = await start($, on)
  const reason = 'decision_open needs a title and a question.'

  expect(refused(await open($, { title: '   ', question: NAME.question }))).toContain(reason)
  expect(refused(await open($, { title: NAME.title, question: '  ' }))).toContain(reason)
  expect(records.sets).toHaveLength(0)
  expect(answered(await open($, NAME)).pending).toBe(1)
})

test('a close of a decision that load brought in from the store returns pending: 0, and deletes its store key', async ($, on) => {
  const records = await start($, on, { store: { 'decision:dkept': stored('dkept', ROOT) } })

  expect(answered(await close($, 'dkept'))).toEqual({ id: 'dkept', pending: 0 })
  expect(records.deletes.map(removal => removal.key)).toEqual(['decision:dkept'])
  expect(records.stored()).toEqual({})
})

test('when each store.set answers isSet: false, the open is denied after 5 writes, and a later open returns pending: 1', async ($, on) => {
  const records = await start($, on)
  const reason = 'The store refused the decision 5 times. Call decision_open again.'
  records.failNextSet(5)

  expect(refused(await open($, NAME))).toContain(reason)
  expect(records.sets).toHaveLength(5)
  expect(records.sets.every(write => write.ifVersion === 0)).toBe(true)
  expect(new Set(records.sets.map(write => write.key)).size).toBe(5)
  expect(records.stored()).toEqual({})

  const later = answered(await open($, COLOUR))

  expect(later.pending).toBe(1)
  expect(records.sets).toHaveLength(6)

  // The id that the atom holds counts as one of the 5 attempts.
  records.failNextSet(5)

  expect(refused(await open($, NAME))).toContain(reason)
  expect(records.sets).toHaveLength(10)
  expect(Object.keys(records.stored())).toEqual([`decision:${later.id}`])
})
