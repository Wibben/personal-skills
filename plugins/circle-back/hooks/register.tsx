// circle-back: the model records each decision that waits for the user with
// `decision_open`, and closes it with `decision_close`. The band shows the
// count. On the terminal, the band expands to one tab for each decision. On
// the other surfaces, the pane lists the decisions.

import { atom, read, update } from 'claude-code'
import type { Elements, EngineInterface, Register } from 'claude-code'

import type { BandView, Decision, DecisionOption } from '../types'
import {
  BAND_OPTIONS,
  TITLE_CHARS,
  age,
  askPrompt,
  askableDecisions,
  askedDecisions,
  bandLines,
  blockingCount,
  chatRow,
  fillText,
  folderName,
  isDecision,
  newId,
  openList,
  parseOpen,
  sourceLabel,
  stepId,
  storeKey,
  tabTitle,
} from './decisions'

// The `lib` of tsconfig.json has no timer, and the engine runs one.
declare function setTimeout(run: () => void, ms: number): unknown

// Change the tag when the fields of a decision change: it declines what an
// earlier version stored, which outlives a reload.
const decisions = atom({ plugin: 'circle-back', key: 'decisions' } as const, [], { shape: 'decisions-1' })

/** The stored decisions of the other projects, read-only: `decisions` never holds one. */
const others = atom({ plugin: 'circle-back', key: 'others' } as const, [], { shape: 'decisions-1' })

/** The initial state of the band: collapsed, with the first decision selected. */
const COLLAPSED: BandView = { isExpanded: false }

const view = atom({ plugin: 'circle-back', key: 'view' } as const, COLLAPSED)

/**
 * The ids of the blocking decisions that no dialog and no request asked yet.
 * An id enters only in the `decision_open` hook, so the mod sends at most one
 * request for each blocking decision. The state outlives a reload, and the
 * variables of the module do not.
 */
const unasked = atom({ plugin: 'circle-back', key: 'unasked' } as const, [])

const PANE = 'circle-back'

/** The pane in the full window: the dock beside the transcript is too narrow. */
const OPEN = { id: PANE, title: 'Circle back', focus: true, closeOnEscape: true, placement: 'full' } as const

/** The chord at the prompt that collapses the expanded band, or else does what `/circle-back` does. */
const KEY = 'ctrl+x c'

/** The chord at the prompt that selects the next decision of the expanded band. */
const NEXT_KEY = 'ctrl+x n'

/** The chord at the prompt that selects the previous decision of the expanded band. */
const PREVIOUS_KEY = 'ctrl+x p'

/** The most rows that the expanded band takes: `maxRows` is the full terminal height on the main screen. */
const BAND_ROWS = 20

const TOOL_HINT = '1-9 answer · ctrl+x n/p tab · ctrl+x c close'

const ASK_HINT = 'answer in the dialog · ctrl+x n/p tab · ctrl+x c close'

const OTHER_HINT = 'answer in that project · ctrl+x n/p tab · ctrl+x c close'

const NOTHING = 'Nothing to circle back on.'

/** The name of `decision_open` in a call of the model. */
const OPEN_TOOL = 'mcp__circle-back__decision_open'

/** The name of `decision_close` in a call of the model. */
const CLOSE_TOOL = 'mcp__circle-back__decision_close'

/** The ids that `decision_open` tries before it refuses. */
const ATTEMPTS = 5

/** What a tool answers when its hook throws or overruns its budget. */
const FAILED = 'circle-back failed. Call the tool again.'

/**
 * The text of the band for `count` open decisions of the project, `blocking`
 * of them blocking, and `elsewhere` of the other projects.
 */
function bandText(count: number, elsewhere = 0, blocking = 0): string {
  const here = blocking === 0 ? `${count} to circle back on` : `${count} to circle back on (${blocking} blocking)`

  if (elsewhere === 0) {
    return `⟲ ${here}`
  }

  return count === 0 ? `⟲ ${elsewhere} in other projects` : `⟲ ${here} · ${elsewhere} in other projects`
}

/**
 * Puts the stored tool decisions of the session's project in `decisions`, in
 * place of the tool decisions that it holds. Keeps each ask decision and each
 * blocking decision, because the store never holds one.
 * Puts the stored decisions of the other projects in `others`, in the order
 * of their project, so the tabs of one project stay together.
 *
 * @returns the decisions that `decisions` holds now
 */
async function load($: EngineInterface): Promise<Decision[]> {
  const project = await $.session.root()
  const stored: Decision[] = []
  const elsewhere: Decision[] = []

  for (const key of await $.store.keys()) {
    if (!key.startsWith(storeKey(''))) {
      continue
    }
    const value = await $.store.get(key)

    if (isDecision(value) && value.project === project) {
      stored.push(value)
    } else if (isDecision(value)) {
      elsewhere.push(value)
    }
  }
  await update($, others, () => elsewhere.sort((first, second) => first.project.localeCompare(second.project)))

  return update($, decisions, held => [
    ...held.filter(decision => decision.source === 'ask' || decision.blocking === true),
    ...stored,
  ])
}

/**
 * Loads the decisions, and opens the pane when one is open. A failed load or
 * open shows a toast.
 *
 * @returns the count of the open decisions, or undefined when the load or the open failed
 */
async function openPane($: EngineInterface): Promise<number | undefined> {
  try {
    const { length } = await load($)

    if (length > 0) {
      await $.ui.open(OPEN)
    }

    return length
  } catch (error: unknown) {
    $.ui.toast(`circle-back could not open its pane: ${String(error)}`)

    return undefined
  }
}

/**
 * Removes the decisions `ids` from the atom. When no decision of the project
 * stays open, closes the pane. When no decision of any project stays open
 * either, collapses the band, so a later decision starts collapsed.
 *
 * @returns the count of the decisions of the project that stay open
 */
async function removeDecisions($: EngineInterface, ids: readonly string[]): Promise<number> {
  const held = await update($, decisions, list => list.filter(decision => !ids.includes(decision.id)))

  if (held.length === 0) {
    try {
      if ((await read($, others)).length === 0) {
        await update($, view, () => COLLAPSED)
      }
    } finally {
      // A refused close leaves the pane on its empty text. The decisions are
      // removed either way.
      await $.ui.close({ id: PANE }).catch(() => undefined)
    }
  }

  return held.length
}

/**
 * Removes the decision `id` from the store and from the atom, as
 * `removeDecisions` does. A blocking decision has no store key to remove.
 *
 * @returns the count of the decisions of the project that stay open
 */
async function closeDecision($: EngineInterface, id: string): Promise<number> {
  if (!(await read($, decisions)).some(decision => decision.id === id && decision.blocking === true)) {
    await $.store.delete(storeKey(id))
  }

  return removeDecisions($, [id])
}

/** Closes the decision `id` for a Done Button of the pane and of the band. Shows a toast when the close fails. */
async function pressDone($: EngineInterface, id: string): Promise<void> {
  await closeDecision($, id).catch((error: unknown) =>
    $.ui.toast(`circle-back could not close the decision: ${String(error)}`),
  )
}

/**
 * Puts the answer `option` of `decision` in the prompt box, for an answer
 * Button of the pane and of the band. Shows a toast when the prompt box does
 * not take it.
 *
 * @returns whether the prompt box took the answer
 */
async function fillAnswer($: EngineInterface, decision: Decision, option: DecisionOption): Promise<boolean> {
  // A rejected fill is a fill that the prompt box did not take.
  const isFilled = await $.prompt.fill({ text: fillText(decision, option), mode: 'append' }).then(
    filled => filled.isFilled,
    () => false,
  )

  if (!isFilled) {
    $.ui.toast('The prompt box did not take the answer.')
  }

  return isFilled
}

/**
 * Sends the model one request to ask the decisions `askable` with
 * `AskUserQuestion`. Shows a toast when the request does not enter. Never
 * rejects.
 */
function askByModel($: EngineInterface, askable: readonly Decision[]): void {
  // The engine refuses a submit while the hook of the command or the key
  // runs, so the submit starts after the hook answered.
  setTimeout(() => {
    void $.prompt.submit({ text: askPrompt(askable) }).then(
      answer => {
        if (answer.drop !== undefined) {
          $.ui.toast(`circle-back could not send the request: ${answer.drop}`)
        }
      },
      (error: unknown) => $.ui.toast(`circle-back could not send the request: ${String(error)}`),
    )
  }, 0)
}

/** Removes the ids of `asked` from `unasked`, so the turn end does not ask them again. */
async function markAsked($: EngineInterface, asked: readonly Decision[]): Promise<void> {
  await update($, unasked, ids => ids.filter(id => !asked.some(decision => decision.id === id)))
}

/**
 * Loads the decisions for `/circle-back` and `ctrl+x c` on the terminal. When
 * a project has an open decision, it expands the band for `isList` or when
 * this project has no tool decision. Else it collapses the band, and sends
 * the model the request.
 *
 * @returns the count of the open decisions of this project, and of the other projects
 */
async function openAnswers($: EngineInterface, isList: boolean): Promise<{ count: number; elsewhere: number }> {
  const list = await load($)
  const elsewhere = (await read($, others)).length
  const askable = askableDecisions(list)

  if (list.length === 0 && elsewhere === 0) {
    return { count: 0, elsewhere }
  }
  const isExpanded = isList || askable.length === 0

  await update($, view, current => ({ ...current, isExpanded }))
  if (!isExpanded) {
    await markAsked($, askable)
    askByModel($, askable)
  }

  return { count: list.length, elsewhere }
}

/**
 * Sends the model one request to ask each blocking decision of `unasked` that
 * is still open, and collapses the band. While the prompt box holds text, it
 * sends nothing, and the ids wait for the next turn end.
 */
async function askBlocking($: EngineInterface): Promise<void> {
  const ids = await read($, unasked)
  const askable = askableDecisions(await read($, decisions)).filter(decision => ids.includes(decision.id))

  if (askable.length === 0 || (await $.prompt.read()).text.trim() !== '') {
    return
  }
  await markAsked($, askable)
  await update($, view, current => ({ ...current, isExpanded: false }))
  askByModel($, askable)
}

/** Writes the view of the band for a band Button. Shows a toast when the write fails. */
async function pressView($: EngineInterface, change: (current: BandView) => BandView): Promise<void> {
  await update($, view, change).catch((error: unknown) =>
    $.ui.toast(`circle-back could not change the band: ${String(error)}`),
  )
}

/** Selects the decision `by` tabs after the selected one, when the band is expanded. */
async function step($: EngineInterface, by: number): Promise<void> {
  const ids = [...(await read($, decisions)), ...(await read($, others))].map(decision => decision.id)

  await update($, view, current => {
    const selected = stepId(ids, current.selected, by)

    return current.isExpanded && selected !== undefined ? { ...current, selected } : current
  })
}

/**
 * The expanded band: the tab row, then the selected decision with its options
 * numbered from 1. It cuts the text to `rows` rows and `columns` columns, but it keeps
 * one row of text and one character for each tab, so many options or tabs can overflow it.
 * The tabs of `elsewhere`, the decisions of the other projects, are dim and read-only.
 */
function expandedBand(
  $: EngineInterface,
  { Box, Button, Text }: Elements['terminal'],
  tabs: readonly Decision[],
  elsewhere: readonly Decision[],
  shown: Decision,
  fit: { rows: number; columns: number; now: number },
) {
  const chars = Math.max(Math.floor((fit.columns - 4) / tabs.length) - 2, 1)
  const lines = bandLines(shown, fit.rows)
  const isOther = elsewhere.includes(shown)
  // A pick from here fills this session's prompt, where the model cannot
  // close the decision of another project.
  const isAnswerable = shown.source === 'tool' && !isOther

  return (
    <Box flexDirection="column" borderStyle="round">
      <Box>
        <Text>⟲</Text>
        {tabs.map(decision => {
          const isDim = elsewhere.includes(decision)
          const title = isDim ? `${folderName(decision.project)}: ${decision.title}` : decision.title

          return (
            <Button
              key={'tab-' + decision.id}
              label={title}
              plain
              onPress={() => pressView($, current => ({ ...current, isExpanded: true, selected: decision.id }))}
            >
              <Text inverse={decision.id === shown.id} dimColor={isDim}>{` ${tabTitle(title, chars)} `}</Text>
            </Button>
          )
        })}
      </Box>
      <Text bold wrap="truncate-end">
        {`${shown.title} · ${age(shown.askedAt, fit.now)}, ${isOther ? `in ${shown.project}` : sourceLabel(shown)}`}
      </Text>
      {lines.question > 0 && <Text maxLines={lines.question}>{shown.question}</Text>}
      {lines.recommendation > 0 && (
        <Text maxLines={lines.recommendation}>{`Recommendation: ${shown.recommendation ?? ''}`}</Text>
      )}
      {lines.context > 0 && <Text maxLines={lines.context}>{shown.context ?? ''}</Text>}
      {shown.options.slice(0, BAND_OPTIONS).map((option, index) => (
        <Box gap="sm">
          {isAnswerable ? (
            <Button
              key={'answer-' + shown.id + '-' + index}
              label={option.label}
              hotkey={String(index + 1)}
              plain
              onPress={async () => {
                // The band collapses, so the user sees the prompt and sends it.
                if (await fillAnswer($, shown, option)) {
                  await pressView($, current => ({ ...current, isExpanded: false }))
                }
              }}
            />
          ) : (
            <Text>{option.label}</Text>
          )}
          {option.description !== undefined && (
            <Text dimColor wrap="truncate-end">
              {option.description}
            </Text>
          )}
        </Box>
      ))}
      <Box gap="sm">
        {isAnswerable && (
          <Button
            key={'done-' + shown.id}
            label="Done"
            hotkey="0"
            plain
            onPress={() => pressDone($, shown.id)}
          />
        )}
        <Text dimColor>{isOther ? OTHER_HINT : isAnswerable ? TOOL_HINT : ASK_HINT}</Text>
      </Box>
    </Box>
  )
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await load($)
    await $.tool.register({
      name: 'decision_open',
      description:
        "Records a decision that waits for the user. Call it each time that you stop for the user's decision. Set blocking to true when the work cannot continue before the user answers. For a blocking decision, circle-back sends you a request to ask it with AskUserQuestion when your turn ends, so do not ask it yourself. A decision that is not blocking stays in the list until the user opens it, so do not ask it by yourself. Ask it when a circle-back request lists it. Call decision_close when the user answers.",
      isDeferred: false,
      inputSchema: {
        type: 'object',
        properties: {
          title: { type: 'string', description: `A short name for the decision, up to ${TITLE_CHARS} characters.` },
          question: { type: 'string', description: 'The question, in full.' },
          context: { type: 'string', description: 'What the user must know to decide.' },
          recommendation: { type: 'string', description: 'The answer that you recommend, and why.' },
          options: {
            type: 'array',
            items: {
              type: 'object',
              properties: { label: { type: 'string' }, description: { type: 'string' } },
              required: ['label'],
            },
          },
          blocking: {
            type: 'boolean',
            description:
              'True when the work cannot continue before the user answers. Leave it out for a decision that can wait.',
          },
        },
        required: ['title', 'question'],
      },
    })
    await $.tool.register({
      name: 'decision_close',
      description: 'Closes a decision that decision_open recorded, when the user answers it.',
      isDeferred: false,
      inputSchema: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'The id that decision_open returned.' },
          answer: { type: 'string', description: "The user's answer." },
        },
        required: ['id', 'answer'],
      },
    })
    await $.command.register({ name: 'circle-back', description: 'Show the decisions that wait for you' })

    return next(e)
  })

  // A blocking decision ends with its session. After a /clear the process
  // and its atoms go on, so the hook removes each one for each reason.
  on('session.end', async ($, e, next) => {
    const ids = (await read($, decisions)).filter(decision => decision.blocking === true).map(decision => decision.id)

    if (ids.length > 0) {
      await removeDecisions($, ids)
    }

    return next(e)
  }).catch(($, e, next) => next(e))

  // A hook that waits for its own prompt.submit in a turn can hang, so the
  // request starts without await, and the answer of the turn stays as it is.
  on('turn.complete', ($, e, next) => {
    if (e.agentId === undefined && e.reason === 'answer') {
      void askBlocking($).catch((error: unknown) => $.ui.toast(`circle-back could not send the request: ${String(error)}`))
    }

    return next(e)
  }).catch(($, e, next) => next(e))

  // The terminal answers with a request to the model or the band in place of
  // the pane: a pane there is too narrow in the dock, and hides the prompt in
  // the full window.
  on('command.run', { command: 'circle-back' }, async ($, e) => {
    if (!(await $.session.surfaces()).includes('terminal')) {
      const count = await openPane($)

      if (count === undefined) {
        return { text: 'circle-back could not open its pane.' }
      }

      return { text: count === 0 ? NOTHING : bandText(count, 0, blockingCount(await read($, decisions))) }
    }
    const { count, elsewhere } = await openAnswers($, e.args.trim() === 'list')
    const blocking = blockingCount(await read($, decisions))

    return { text: count === 0 && elsewhere === 0 ? NOTHING : bandText(count, elsewhere, blocking) }
  }).catch(($, e, next) => {
    $.ui.toast(`circle-back could not open its pane: ${next.error.message ?? next.error.kind}`)

    return { text: 'circle-back could not open its pane.' }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const list = await read($, decisions)
    const isTerminal = e.surface === 'terminal'
    // Only the terminal shows the other projects: Open shows a pane of this project only.
    const elsewhere = isTerminal ? await read($, others) : []
    const { isExpanded, selected } = await read($, view)

    if (list.length + elsewhere.length === 0 || e.props.hasSurvey) {
      return next(e)
    }

    if (isTerminal && isExpanded && !e.props.isCollapsed) {
      const fit = { rows: Math.min(e.props.maxRows, BAND_ROWS), columns: e.props.bodyColumns, now: await $.clock.now() }
      const tabs = [...list, ...elsewhere]
      const shown = tabs.find(decision => decision.id === selected) ?? tabs[0]

      if (shown !== undefined) {
        return expandedBand($, $.ui.resolve(e), tabs, elsewhere, shown, fit)
      }
    }
    const { Box, Button, Text } = $.ui.resolve(e)
    const blocking = blockingCount(list)

    // The terminal expands the band with the key, so its band has no Button.
    return (
      <Box gap="sm" borderStyle="round">
        <Text>
          {isTerminal
            ? `${bandText(list.length, elsewhere.length, blocking)} · ${KEY}`
            : bandText(list.length, 0, blocking)}
        </Text>
        {!isTerminal && <Button key="open" label="Open" hotkey="o" onPress={() => openPane($)} />}
      </Box>
    )
  })

  // The key waits 50 ms at most for this hook, so the hook does not wait for
  // the read of the store.
  on('ui.key', { component: 'Prompt', key: KEY }, async $ => {
    if ((await read($, view)).isExpanded) {
      await update($, view, current => ({ ...current, isExpanded: false }))

      return {}
    }
    void openAnswers($, false).then(
      ({ count, elsewhere }) => {
        if (count === 0 && elsewhere === 0) {
          $.ui.toast(NOTHING)
        }
      },
      (error: unknown) => $.ui.toast(`circle-back could not load the decisions: ${String(error)}`),
    )

    return {}
  }).catch(($, e, next) => next(e))

  on('ui.key', { component: 'Prompt', key: NEXT_KEY }, async $ => {
    await step($, 1)

    return {}
  }).catch(($, e, next) => next(e))

  on('ui.key', { component: 'Prompt', key: PREVIOUS_KEY }, async $ => {
    await step($, -1)

    return {}
  }).catch(($, e, next) => next(e))

  // An answer Button only fills the prompt box: the model closes the
  // decision when the user sends the answer. An ask decision has no Button,
  // because its dialog takes the answer.
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Button, Markdown, Text } = $.ui.resolve(e)
    const list = await read($, decisions)

    if (list.length === 0) {
      return <Text dimColor>{NOTHING}</Text>
    }
    const now = await $.clock.now()

    return (
      <Box flexDirection="column" gap="sm">
        {list.map(decision => (
          <Box flexDirection="column">
            <Text bold>{decision.title}</Text>
            <Text dimColor>
              {age(decision.askedAt, now)}, {sourceLabel(decision)}
            </Text>
            <Markdown text={decision.question} />
            {decision.context !== undefined && <Markdown text={decision.context} />}
            {decision.recommendation !== undefined && <Text>Recommendation: {decision.recommendation}</Text>}
            {decision.options.map((option, index) => (
              <Box gap="sm">
                {decision.source === 'ask' ? (
                  <Text>{option.label}</Text>
                ) : (
                  <Button
                    key={'answer-' + decision.id + '-' + index}
                    label={option.label}
                    onPress={() => fillAnswer($, decision, option)}
                  />
                )}
                {option.description !== undefined && <Text dimColor>{option.description}</Text>}
              </Box>
            ))}
            {decision.source === 'tool' && (
              <Button
                key={'done-' + decision.id}
                label="Done"
                onPress={() => pressDone($, decision.id)}
              />
            )}
          </Box>
        ))}
      </Box>
    )
  })

  // An answer at tool.call skips the permission check: the model records a
  // decision while the user is away. Each tool writes only this mod's store.
  on('tool.call', { tool: OPEN_TOOL }, async ($, e) => {
    const draft = parseOpen(e)

    if (typeof draft === 'string') {
      return { deny: draft }
    }
    const now = await $.clock.now()
    const project = await $.session.root()
    const held = await read($, decisions)

    // A claim with ifVersion 0 fails when another session holds the key. An
    // id that the atom holds uses one of the attempts. A blocking decision is
    // never stored, and its prefix b keeps its id apart from each store key.
    for (let attempt = 0; attempt < ATTEMPTS; attempt += 1) {
      const id = newId(draft.blocking === true ? 'b' : 'd', now, attempt)

      if (held.some(decision => decision.id === id)) {
        continue
      }
      const decision: Decision = { v: 1, id, ...draft, askedAt: now, source: 'tool', project }
      const isSet = draft.blocking === true || (await $.store.set(storeKey(id), decision, { ifVersion: 0 })).isSet

      if (isSet) {
        if (draft.blocking === true) {
          await update($, unasked, ids => [...ids, id])
        }
        const list = await update($, decisions, open => [...open, decision])

        return { result: `Opened decision ${id}. ${list.length} pending.` }
      }
    }

    return { deny: `The store refused the decision ${ATTEMPTS} times. Call decision_open again.` }
  }).catch(() => ({ deny: FAILED }))

  on('tool.call', { tool: CLOSE_TOOL }, async ($, e) => {
    const { id } = e
    const held = await read($, decisions)

    if (typeof id !== 'string' || !held.some(decision => decision.id === id && decision.source === 'tool')) {
      const open = openList(held)

      return { deny: `No open decision ${String(id)}. ${open === '' ? 'No decision is open.' : `Open decisions: ${open}.`}` }
    }

    return { result: `Closed decision ${id}. ${await closeDecision($, id)} pending.` }
  }).catch(() => ({ deny: FAILED }))

  // A call of the two tools takes one short row. The full view, a failed
  // call, and an interrupted call keep the engine's row.
  on('ui.render', { component: 'ToolUse', props: { tool: [OPEN_TOOL, CLOSE_TOOL] } }, ($, e, next) => {
    if (e.props.isExpanded === true || e.props.isErrored || e.props.isInterrupted) {
      return next(e)
    }
    const { Text } = $.ui.resolve(e)

    return (
      <Text wrap="truncate-end">
        <Text weight="bold">⟲ Circle back</Text>
        <Text dimColor>{chatRow(e.props.tool === OPEN_TOOL, e.props.input)}</Text>
      </Text>
    )
  })

  // Each question of an open dialog counts as an ask decision until the
  // dialog ends. An ask decision is never stored: its dialog ends with the
  // session. A question of an open tool decision already counts. An error in
  // the mod never stops the dialog.
  on('tool.call', { tool: 'AskUserQuestion' }, async ($, e, next) => {
    let ids: string[] = []

    try {
      const held = await read($, decisions)
      const now = await $.clock.now()
      const project = await $.session.root()
      const asked = e.questions.flatMap((entry, index): Decision[] => {
        const isHeld = askedDecisions([entry], held).length > 0
        const draft = parseOpen({ title: entry.header, question: entry.question, options: entry.options })

        return isHeld || typeof draft === 'string'
          ? []
          : [{ v: 1, id: newId('a', now, index), ...draft, askedAt: now, source: 'ask', project }]
      })

      ids = asked.map(decision => decision.id)
      await update($, decisions, held => [...held, ...asked])
      // The model asked these blocking decisions, so the turn end does not ask them again.
      await markAsked($, askedDecisions(e.questions, held))
    } catch {
      // The dialog runs without its decisions.
    }

    try {
      return await next(e)
    } finally {
      if (ids.length > 0) {
        await removeDecisions($, ids)
      }
    }
  }).catch(($, e, next) => next(e))

  // The dialog shows no recommendation and no context, so the rows above it
  // show them for each open tool decision that it asks.
  on('ui.render', { component: 'AskUserQuestion' }, async ($, e, next) => {
    const asked = askedDecisions(e.props.questions, await read($, decisions)).filter(
      decision => decision.recommendation !== undefined || decision.context !== undefined,
    )

    if (asked.length === 0) {
      return next(e)
    }
    const { Box, Text } = $.ui.resolve(e)

    return (
      <Box flexDirection="column">
        {asked.map(({ title, recommendation, context }) => (
          <Box flexDirection="column">
            {recommendation !== undefined && <Text wrap="truncate-end">{`${title}: Recommendation: ${recommendation}`}</Text>}
            {context !== undefined && (
              <Text dimColor wrap="truncate-end">
                {`${title}: ${context}`}
              </Text>
            )}
          </Box>
        ))}
        {await next(e)}
      </Box>
    )
  })
}
