// The engine beneath circle-back in a test: each case calls `start` first.

import type {
  CommandSpec,
  On,
  PaneOpenArgs,
  RenderSurface,
  SessionEndReason,
  ToolCallResult,
  TurnCompleteInput,
  TurnCompleteResult,
} from 'claude-code'
import { expect, mock } from 'claude-code/testing'
import type { Engine, MockClock } from 'claude-code/testing'

export const OPEN = 'mcp__circle-back__decision_open'
export const CLOSE = 'mcp__circle-back__decision_close'

/** What the engine's own `/circle-back` answers when no hook of the mod does. */
export const ENGINE_COMMAND_TEXT = 'engine ran the command'

/** The project of the test session: what `$.session.root()` answers. */
export const ROOT = '/work/acme'

/** A project that is not the session's. */
export const OTHER_ROOT = '/work/other'

/** The clock time at the start of each case, in milliseconds. */
export const NOW = 1_800_000_000_000

export const PANE_ID = 'circle-back'

/** The band above the prompt, as the terminal mounts it. */
export const BAND = {
  plugin: 'circle-back',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 12,
    bodyColumns: 75,
    scroll: { offset: 0, bodyRows: 12 },
    view: {},
  },
} as const

/** The pane of the decisions, as a surface mounts it. */
export const PANE = {
  plugin: 'circle-back',
  component: 'Pane',
  requestId: PANE_ID,
  props: {
    title: 'Circle back',
    isFocused: true,
    bodyColumns: 60,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

export type StoreWrite = { key: string; value: unknown; ifVersion?: number }

export type StoreRemoval = { key: string; ifVersion?: number }

/** An engine answer that `rejectNext` can make the mod's call reject. */
export type Refusable =
  | 'ui.open'
  | 'ui.close'
  | 'store.delete'
  | 'store.keys'
  | 'prompt.fill'
  | 'prompt.submit'
  | 'prompt.read'

export type StartOptions = {
  /** What the store holds before the session starts. */
  store?: Readonly<Record<string, unknown>>
  /** What each `prompt.fill` answers as `isFilled`; true when not given. */
  isFilled?: boolean
  /** What `$.session.surfaces()` answers; `['terminal']` when not given. */
  surfaces?: readonly RenderSurface[]
  /** The reason that each `prompt.submit` answers as `{ drop }`; the prompt enters when not given. */
  submitDrop?: string
  /** The text of the prompt box that `prompt.read` answers; empty when not given. */
  draft?: string
}

/** What the mod did beneath it, in call order, and the handles of the case. */
export type Records = {
  clock: MockClock
  sets: StoreWrite[]
  deletes: StoreRemoval[]
  /** Makes the next `count` (1 when not given) `store.set` calls with `ifVersion` answer `isSet: false`. */
  failNextSet: (count?: number) => void
  /**
   * Makes the next test hook of `event` throw `Error('refused')` before it
   * records or changes anything. The hook after that answers as before.
   */
  rejectNext: (event: Refusable) => void
  /** Writes a value as another session does: no record in `sets`. */
  put: (key: string, value: unknown) => void
  /** Removes a key as another session does: no record in `deletes`. */
  drop: (key: string) => void
  /** What the store holds now, key by key. */
  stored: () => Record<string, unknown>
  commands: CommandSpec[]
  opens: PaneOpenArgs[]
  closes: string[]
  statuses: (string | undefined)[]
  toasts: string[]
  fills: { text: string; mode: string }[]
  /** The text of each `prompt.submit` that reached the engine beneath the mod, a dropped one included. */
  submits: string[]
  /** Changes the text of the prompt box that each later `prompt.read` answers, as the user types it. */
  setDraft: (text: string) => void
}

type Held = { value: unknown; version: number }

/** A JSON copy, as the engine's store keeps a value. */
function copy(value: unknown): unknown {
  return value === undefined ? undefined : JSON.parse(JSON.stringify(value))
}

/** Registers the engine's answers beneath the mod, then starts the session. */
export async function start(
  $: Engine,
  on: On,
  options: StartOptions = {},
): Promise<Records> {
  const root = ROOT
  const isFilled = options.isFilled ?? true
  const held = new Map<string, Held>()
  let lastVersion = 0
  let failedSetsLeft = 0
  const armed = new Set<Refusable>()
  let draft = options.draft ?? ''

  // Each refused call of the mod rejects, as a failed engine call does.
  const refuseIfArmed = (event: Refusable): void => {
    if (armed.delete(event)) {
      throw new Error('refused')
    }
  }

  const put = (key: string, value: unknown): void => {
    lastVersion += 1
    held.set(key, { value: copy(value), version: lastVersion })
  }

  for (const [key, value] of Object.entries(options.store ?? {})) {
    put(key, value)
  }

  const records: Records = {
    clock: mock.clock(on, { now: NOW }),
    sets: [],
    deletes: [],
    failNextSet: (count = 1) => {
      failedSetsLeft = count
    },
    rejectNext: event => {
      armed.add(event)
    },
    put,
    drop: key => {
      held.delete(key)
    },
    stored: () =>
      Object.fromEntries([...held].map(([key, { value }]) => [key, copy(value)])),
    commands: [],
    opens: [],
    closes: [],
    statuses: [],
    toasts: [],
    fills: [],
    submits: [],
    setDraft: text => {
      draft = text
    },
  }

  on('store.keys', () => {
    refuseIfArmed('store.keys')

    return { value: [...held.keys()] }
  })

  on('store.get', (_, e) => {
    const entry = held.get(e.key)
    const value = copy(entry?.value)

    return e.isVersioned ? { value, version: entry?.version ?? 0 } : { value }
  })

  on('store.set', (_, e) => {
    records.sets.push({
      key: e.key,
      value: copy(e.value),
      ...(e.ifVersion === undefined ? {} : { ifVersion: e.ifVersion }),
    })
    const standing = held.get(e.key)?.version ?? 0

    if (e.ifVersion === undefined) {
      lastVersion += 1
      held.set(e.key, { value: copy(e.value), version: lastVersion })

      return { value: undefined }
    }
    if (failedSetsLeft > 0 || standing !== e.ifVersion) {
      failedSetsLeft = Math.max(failedSetsLeft - 1, 0)

      // A failed claim: another session holds the key.
      return { value: { isSet: false, version: Math.max(standing, 1) } }
    }
    lastVersion += 1
    held.set(e.key, { value: copy(e.value), version: lastVersion })

    return { value: { isSet: true, version: lastVersion } }
  })

  on('store.delete', (_, e) => {
    refuseIfArmed('store.delete')
    records.deletes.push({
      key: e.key,
      ...(e.ifVersion === undefined ? {} : { ifVersion: e.ifVersion }),
    })
    const standing = held.get(e.key)?.version ?? 0

    if (e.ifVersion === undefined) {
      held.delete(e.key)

      return { value: undefined }
    }
    if (standing !== e.ifVersion) {
      return { value: { isDeleted: false, version: standing } }
    }
    held.delete(e.key)

    return { value: { isDeleted: true, version: 0 } }
  })

  on('session.root', () => ({ value: root }))

  on('session.surfaces', () => ({ value: options.surfaces ?? ['terminal'] }))

  on('tool.register', (_, e) => {
    return { value: { tool: `mcp__circle-back__${e.name}` } }
  })

  on('command.register', (_, e) => {
    records.commands.push(e)

    return { value: { command: e.name } }
  })

  on('ui.open', (_, e) => {
    refuseIfArmed('ui.open')
    records.opens.push(e)

    return { value: { isPlaced: true } }
  })

  on('ui.close', (_, e) => {
    refuseIfArmed('ui.close')
    records.closes.push(e.id)

    return { value: undefined }
  })

  on('ui.status', (_, e) => {
    records.statuses.push(e.text)

    return { value: undefined }
  })

  on('ui.toast', (_, e) => {
    records.toasts.push(e.text)

    return { value: undefined }
  })

  on('prompt.fill', (_, e) => {
    refuseIfArmed('prompt.fill')
    records.fills.push({ text: e.text, mode: e.mode })

    return { isFilled }
  })

  on('prompt.submit', (_, e) => {
    refuseIfArmed('prompt.submit')
    records.submits.push(e.text)

    return options.submitDrop === undefined ? { text: e.text } : { drop: options.submitDrop }
  })

  on('prompt.read', () => {
    refuseIfArmed('prompt.read')

    return { value: { text: draft, cursor: 0 } }
  })

  on('turn.complete', (_, e) => ({ text: e.answer }))

  on('command.run', () => ({ text: ENGINE_COMMAND_TEXT }))

  on('session.start', (_, e) => ({ cwd: e.cwd }))

  on('session.end', (_, e) => ({ sessionId: e.sessionId }))

  // The session runs in a subfolder, so the project comes from the root only.
  await $.session.start({
    cwd: `${root}/src`,
    surface: 'terminal',
    isInteractive: true,
  })

  return records
}

/** The session `s1` ends for `reason`, such as `clear` for a `/clear`. */
export function sessionEnds($: Engine, reason: SessionEndReason): Promise<unknown> {
  return $.session.end({ reason, sessionId: 's1', resume: { id: 's1' } })
}

/**
 * A model turn of the main loop ends with the answer `Done.` and the reason
 * `answer`. `fields` replaces or adds fields, such as `agentId` for a
 * subagent's turn, or `reason: 'refusal'` with its `refusal`.
 */
export function turnEnds(
  $: Engine,
  fields: Readonly<Record<string, unknown>> = {},
): Promise<TurnCompleteResult> {
  const input = {
    answer: 'Done.',
    durationMs: 1,
    isAborted: false,
    turnId: 't1',
    reason: 'answer',
    ...fields,
  } as TurnCompleteInput

  return $.turn.complete(input)
}

/** The strings under `node`, in document order, with no separator. */
function strings(node: unknown): string {
  if (typeof node === 'string') {
    return node
  }
  const { children } = (node ?? {}) as { children?: unknown }

  return Array.isArray(children) ? children.map(strings).join('') : ''
}

/** The texts that `node` shows outside its Buttons: one item for each outermost Text or loose string. */
function texts(node: unknown): string[] {
  if (typeof node === 'string') {
    return [node]
  }
  const { type, children } = (node ?? {}) as { type?: unknown; children?: unknown }

  if (type === 'Text') {
    return [strings(node)]
  }
  if (type === 'Button' || !Array.isArray(children)) {
    return []
  }
  return children.flatMap(texts)
}

/**
 * What the engine shows in its own place: the text of `engineDraws`, and what
 * `shownOf` gives for the node of the engine. The test kit draws that node as
 * `{ type: 'engine' }`, and refuses the Text of `engineDraws` in its place for
 * `AskUserQuestion`.
 */
export const ENGINE = 'engine'

/** What a drawn tree shows, in document order: the text of each outermost Text, and `ENGINE` for the node of the engine. */
export function shownOf(node: unknown): string[] {
  const { type, children } = (node ?? {}) as { type?: unknown; children?: unknown }

  if (type === 'engine') {
    return [ENGINE]
  }
  if (type === 'Text' || typeof node === 'string') {
    return texts(node)
  }
  return Array.isArray(children) ? children.flatMap(shownOf) : []
}

/** The first element of a drawing that `plugin` drew as its own part, or undefined. */
function part(node: unknown, plugin: string): unknown {
  const { part: owner, children } = (node ?? {}) as { part?: { plugin?: unknown }; children?: unknown }

  if (owner?.plugin === plugin) {
    return node
  }
  if (!Array.isArray(children)) {
    return undefined
  }
  for (const child of children) {
    const found = part(child, plugin)

    if (found !== undefined) {
      return found
    }
  }
  return undefined
}

/**
 * Mounts the band once on `surface` (the terminal when not given), and returns:
 * - `text`: the texts that the mod's part shows outside its Buttons, joined
 *   with one space; the texts of the whole band when the mod draws no part
 * - `button`: its Open Button, and `buttons`: each of its Buttons
 * - `border`: the style and the text of its first Box with a `borderStyle`
 */
export async function band(
  $: Engine,
  props: {
    hasSurvey?: boolean
    isCollapsed?: boolean
    maxRows?: number
    bodyColumns?: number
    view?: { agentId: string }
  } = {},
  surface: 'terminal' | 'desktop' = 'terminal',
) {
  const ui = await $.ui.mount({ ...BAND, surface, props: { ...BAND.props, ...props } })
  const drawn = await ui.drawn()
  const text = texts(part(drawn, BAND.plugin) ?? drawn)
    .join(' ')
    .replace(/\s+/g, ' ')
    .trim()
  const button = await ui.find({ type: 'Button', key: 'open' })
  const buttons = await ui.findAll({ type: 'Button' })
  const framed = (await ui.findAll({ type: 'Box' })).find(box => box.props.borderStyle !== undefined)
  await ui.unmount()
  const border = framed === undefined ? undefined : { style: framed.props.borderStyle, text: framed.text }

  return { text, button, buttons, border }
}

/**
 * The text of the terminal band for `count` decisions of the project and no
 * decision of another project, with the key hint. A case with decisions of
 * the other projects writes its expected text as a literal.
 */
export function terminalBand(count: number): string {
  return `⟲ ${count} to circle back on · ctrl+x c`
}

/** The keys of the tab Buttons that the terminal band shows now, sorted. */
export async function tabKeys($: Engine): Promise<(string | undefined)[]> {
  return (await band($)).buttons
    .map(found => found.key)
    .filter(key => key?.startsWith('tab-'))
    .sort()
}

/** Whether `text` holds the decision id `id` as a whole word: an id can start with another id. */
export function holdsId(text: string, id: string): boolean {
  return new RegExp(`\\b${id}\\b`).test(text)
}

/** The first text of the toast when the request to the model does not enter. */
export const NOT_SENT = 'circle-back could not send the request: '

/** What the dialog answers when the user presses Esc. */
export const DISMISSED = {
  result: 'The user dismissed the dialog.',
  text: 'The user dismissed the dialog.',
  isError: true,
} as unknown as ToolCallResult

/** Stands for the engine's own drawing, which shows when the mod draws no row. */
export function engineDraws(on: On): void {
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return Text({ children: [ENGINE] })
  })
}

export type Answer = { id: string; pending: number }

type Seen = {
  deny?: string | undefined
  isError?: boolean | undefined
  text?: string | undefined
  result?: unknown
}

/** The result text of `decision_open` and `decision_close`. */
const ANSWER_TEXT = /^(?:Opened|Closed) decision (\S+)\. (\d+) pending\.$/

/**
 * Checks that the tool answered with the text
 * `Opened decision <id>. <n> pending.` or `Closed decision <id>. <n> pending.`,
 * and returns the `{ id, pending }` of that text.
 */
export function answered(call: ToolCallResult): Answer {
  const seen = call as Seen

  expect(seen.deny).toBeUndefined()
  expect(seen.isError).toBeUndefined()
  // A result that is not a text shows as JSON, so the failure names its shape.
  const text = typeof seen.result === 'string' ? seen.result : `not a text: ${JSON.stringify(seen.result)}`
  expect(text).toMatch(ANSWER_TEXT)
  const [, id = '', pending = ''] = ANSWER_TEXT.exec(text) ?? []

  return { id, pending: Number(pending) }
}

/**
 * Checks that the tool refused the call, and returns the reason.
 *
 * A mod's deny reaches the engine's caller as `{ deny }`, or as an errored
 * result with the reason as `text`.
 */
export function refused(call: ToolCallResult): string {
  const seen = call as Seen

  if (seen.deny !== undefined) {
    return seen.deny
  }
  expect(seen.isError).toBe(true)
  expect(typeof seen.text).toBe('string')

  return seen.text ?? ''
}

/** The model's call of `decision_open`. */
export function open($: Engine, input: Record<string, unknown>): Promise<ToolCallResult> {
  return $.tool.call({ tool: OPEN, ...input })
}

/** The model's call of `decision_close`, with the answer `Yes`. */
export function close($: Engine, id: string): Promise<ToolCallResult> {
  return $.tool.call({ tool: CLOSE, id, answer: 'Yes' })
}

/** A tool decision as an earlier session stored it. */
export function stored(id: string, project: string): Record<string, unknown> {
  return {
    v: 1,
    id,
    title: `Stored ${id}`,
    question: `Which way for ${id}?`,
    options: [{ label: 'Yes' }, { label: 'No' }],
    askedAt: NOW - 3_600_000,
    source: 'tool',
    project,
  }
}

/** The user types `/circle-back` in the prompt box. */
export const TYPED = {
  command: 'circle-back',
  args: '',
  origin: { kind: 'composer' },
  presentation: { isFullscreen: false, columns: 100 },
} as const

/** The user types `/circle-back list`: the band expands as a list, and the model gets no request. */
export const LIST = { ...TYPED, args: 'list' } as const

export const NAME = {
  title: 'Pick a name',
  question: 'Which name does the tool take?',
  context: 'The plugin needs a name before the first upload.',
  recommendation: 'circle-back, because it says what the band is for.',
  options: [
    { label: 'circle-back', description: 'Short, and names the act' },
    { label: 'decisions-pane', description: 'Names the pane' },
  ],
}

export const COLOUR = {
  title: 'Pick a colour',
  question: 'Which colour does the band take?',
  recommendation: 'The theme accent.',
  options: [{ label: 'Accent' }],
}

const ASK = 'AskUserQuestion'

/** One dialog of two questions with different headers. */
export const QUESTIONS = [
  {
    question: 'Which store does the cache use?',
    header: 'Cache store',
    options: [
      { label: 'Memory', description: 'Lost at exit' },
      { label: 'Disk', description: 'Kept between runs' },
    ],
    multiSelect: false,
  },
  {
    question: 'Which log level is the default?',
    header: 'Log level',
    options: [
      { label: 'Info', description: 'One line for each step' },
      { label: 'Debug', description: 'Each call and its answer' },
    ],
    multiSelect: false,
  },
]

/** One question of a call of the dialog, as the test hook gets it. */
export type DialogQuestion = {
  question: string
  header: string
  options: { label: string; description: string }[]
  multiSelect: boolean
}

export type Dialog = {
  /** Resolves when the first call reaches the dialog. */
  reached: Promise<void>
  /**
   * Ends the oldest call that has no answer yet, or the next call to come:
   * it answers `answer`, or throws `answer` when it is an Error.
   */
  end: (answer: ToolCallResult | Error) => void
  /** How many times the call reached the dialog. */
  runs: () => number
  /** The `questions` of each call, in the order of the calls. */
  questions: DialogQuestion[][]
}

/** The answer of one call of the dialog, and the function that gives it. */
type Slot = { answer: Promise<ToolCallResult | Error>; give: (answer: ToolCallResult | Error) => void }

/**
 * Registers the test hook that stands for the dialog. Each call waits until
 * the case ends it, so the case can mount the band and the pane meanwhile.
 * Call it before `start`.
 */
export function dialog(on: On): Dialog {
  let arrive = (): void => undefined
  const reached = new Promise<void>(resolve => {
    arrive = resolve
  })
  const questions: DialogQuestion[][] = []
  const slots: Slot[] = []
  let ended = 0

  const slot = (index: number): Slot => {
    const found = slots[index]

    if (found !== undefined) {
      return found
    }
    let give = (_: ToolCallResult | Error): void => undefined
    const answer = new Promise<ToolCallResult | Error>(resolve => {
      give = resolve
    })
    const made = { answer, give }

    slots[index] = made

    return made
  }

  on('tool.call', { tool: ASK }, async (_, e) => {
    const index = questions.length

    questions.push(copy(e.questions) as DialogQuestion[])
    arrive()
    const answer = await slot(index).answer

    if (answer instanceof Error) {
      throw answer
    }
    return answer
  })

  const end = (answer: ToolCallResult | Error): void => {
    slot(ended).give(answer)
    ended += 1
  }

  return { reached, end, runs: () => questions.length, questions }
}

// The `lib` of tsconfig.json has no timer, and the test kit runs one.
declare function setTimeout(run: () => void, ms: number): unknown

/** Waits `ms` milliseconds, so that a call that must not come has the time to come. */
export function pause(ms = 50): Promise<void> {
  return new Promise<void>(resolve => setTimeout(() => resolve(), ms))
}

/** How long `until` waits, in milliseconds. */
const UNTIL_MS = 1000

/**
 * Resolves when `check()` is true. Calls `check` again after each timer of
 * 0 ms, and rejects after one second. The mod goes on after a dialog ends
 * and after the command answers, so a case waits here for what it does next.
 *
 * @param what what the case waits for, for the text of the rejection
 */
export async function until(check: () => boolean, what = 'the check'): Promise<void> {
  const end = Date.now() + UNTIL_MS

  while (!check()) {
    if (Date.now() > end) {
      throw new Error(`until: no ${what} after ${UNTIL_MS} ms`)
    }
    await pause(0)
  }
}

/** The model's call of `AskUserQuestion` with the two questions. */
export function ask($: Engine): Promise<ToolCallResult> {
  return $.tool.call({ tool: ASK, questions: QUESTIONS })
}
