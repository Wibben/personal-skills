// The contract of circle-back: a decision that waits for the user.

/** One answer that a decision offers. */
export type DecisionOption = { label: string; description?: string }

/**
 * One question that waits for the user. `source` is `tool` for a decision
 * from `decision_open`, and `ask` for one from an `AskUserQuestion` dialog.
 * `project` is the session root of the session that opened it. A tool
 * decision with `blocking` stops the work, ends with its session, and is
 * never stored.
 */
export type Decision = {
  v: 1
  id: string
  title: string
  question: string
  context?: string
  options: DecisionOption[]
  recommendation?: string
  askedAt: number
  source: 'tool' | 'ask'
  project: string
  blocking?: true
}

/**
 * The state of the band on the terminal. `selected` is the id of the
 * decision that the expanded band shows.
 */
export type BandView = { isExpanded: boolean; selected?: string }

/** The `maxLines` of each Text of the expanded band. 0 draws no Text. */
export type BandLines = { question: number; recommendation: number; context: number }

declare module 'claude-code' {
  interface PluginState {
    'circle-back': { decisions: Shaped<Decision[]>; others: Shaped<Decision[]>; view: BandView; unasked: string[] }
  }
}
