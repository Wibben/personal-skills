import { expect, test } from 'claude-code/testing'
import { COLOUR, NAME, TYPED, answered, open, pause, start, until } from './setup'

/** The first line of each request: the mod sends it, and it covers both kinds of decision. */
const FIRST_LINE =
  'The circle-back plugin sends this request. It covers each decision of the list, blocking or not.'

/** The line that tells the model to ask a decision that is not blocking too. */
const OTHER_LINE = 'A decision that is not blocking is in the list because the user asked for it, so ask it too.'

test('request: with one blocking decision and one other decision open, the first line of the prompt.submit of /circle-back is The circle-back plugin sends this request. It covers each decision of the list, blocking or not. The text names the id and the question of both decisions, and holds the line A decision that is not blocking is in the list because the user asked for it, so ask it too.', async ($, on) => {
  const records = await start($, on)
  const colour = answered(await open($, COLOUR))

  // One minute on, so that neither id starts with the other.
  await records.clock.advance(60_000)
  const name = answered(await open($, { ...NAME, blocking: true }))

  await $.command.run(TYPED)
  await until(() => records.submits.length === 1, 'prompt.submit of /circle-back')
  await pause()

  const [text = ''] = records.submits
  const lines = text.split('\n')

  expect(records.submits).toHaveLength(1)
  expect(lines[0]).toBe(FIRST_LINE)
  expect(lines).toContain(OTHER_LINE)
  expect(text).toContain(name.id)
  expect(text).toContain(NAME.question)
  expect(text).toContain(colour.id)
  expect(text).toContain(COLOUR.question)
})
