#!/usr/bin/env node
// Self-test of skills/qc/workflow.js: the review calls and merges of a QC shift, the prompts, the worker reports, and the model of each crew.
// It runs the workflow with stub agents, and uses only the modules of node.
// Usage: node qc_workflow_selftest.js
// Set QC_WORKFLOW to the path of another copy of workflow.js to test that copy.

'use strict'

const fs = require('fs')
const path = require('path')
const { Worker, isMainThread, parentPort, workerData } = require('worker_threads')

const WORKFLOW = process.env.QC_WORKFLOW || path.join(__dirname, '..', 'skills', 'qc', 'workflow.js')
// A wrong build can wait forever, so each case has a time limit. Each case runs in a worker thread, and the main
// thread stops a worker that runs past WORKER_TIMEOUT_MS.
const CASE_TIMEOUT_MS = 10000
const WORKER_TIMEOUT_MS = CASE_TIMEOUT_MS + 5000
const MERGE_LABEL = 'Chief Inspector: merge'
const GREEN_LABEL = 'Chief Inspector: Green'
const GREEN_COMMAND = 'sh /q/green.sh'
const GREEN_FAILED = 'Green failed. No crew is judged, and no edit is applied.'
const GREEN_NOTHING = 'The Green call returned nothing.'
const FINDINGS_LABEL = 'Chief Inspector: findings'
const REVIEWER = 'binc:reviewer'
const REVIEW_REFUSAL = 'Review mode takes no commitsFile and no green'
// The Green call takes more turns than an Inspector call, so a judging call that does not wait for it starts first.
const GREEN_TURNS = 5
// The most characters that a report text of the record can have.
const REPORT_LIMIT = 300

const BASE = { repo: '/repo', base: 'b0', standardsDir: '/skills/coding-standards', projectRules: ['/repo/CLAUDE.md'] }
const SURVEY = { survey: '/q/survey.md', commitsFile: '/q/commits.txt' }
const MODELS = { inspector: { model: 'sonnet', effort: 'medium' }, 'chief-inspector': { model: 'opus', effort: 'high' } }

function workers(count) {
  return {
    inspector: Array.from({ length: count }, (_, index) => `/state/personnel/qc/INSPECTOR-${index + 1}.md`),
    'chief-inspector': ['/state/personnel/qc/CHIEF-INSPECTOR-1.md'],
  }
}

// A history shift has one Inspector, the Record Clerk.
const CLERK = '/state/personnel/qc/INSPECTOR-1.md'

function history(extra) {
  return { ...BASE, mode: 'history', scopeFile: '/q/scope.md', commitsFile: SURVEY.commitsFile, workers: { inspector: [CLERK] }, ...extra }
}

function oneDiff(extra) {
  return { ...BASE, diffFile: '/q/change.diff', scopeFile: '/q/scope.md', diffLines: 10, diffFiles: 1, ...extra }
}

function part(number, diffLines, diffFiles) {
  return { diffFile: `/q/parts/0${number}/change.diff`, scopeFile: `/q/parts/0${number}/scope.md`, diffLines, diffFiles }
}

function twoParts(extra) {
  return { ...BASE, parts: [part(1, 201, 1), part(2, 200, 1)], ...extra }
}

function isMerge(call) {
  return call.label.endsWith(MERGE_LABEL)
}

function isGreen(call) {
  return call.label.endsWith(GREEN_LABEL)
}

// In review mode, a judging call is a verifying call or the findings call.
function isJudge(call) {
  return call.label.includes('Chief Inspector: ') && !isMerge(call) && !isGreen(call)
}

function isFindings(call) {
  return call.label.endsWith(FINDINGS_LABEL)
}

function isVerify(call) {
  return isJudge(call) && !isFindings(call)
}

// The calls that are in flight when a merge starts.
function inFlight(calls, merge) {
  return calls.filter(call => call.start < merge.start && (call.end === null || call.end > merge.start))
}

// The old_text of the verdict that a judging call returns. Each judging call gives its own text.
function oldText(judgeLabel) {
  return `old text from ${judgeLabel}`
}

// The label of one Inspector of the crew that a judging call judges.
function inspectorOf(judgeLabel) {
  const crew = judgeLabel.replace(/^.*Chief Inspector: /, '')
  if (crew === 'Line Inspectors') return 'Line Inspector 1'
  if (crew === 'Surveyors') return 'Surveyor'
  if (crew === 'Stack Reviewers') return 'Stack Reviewer'
  return `${crew} 1`
}

// The one finding that the stub agent of a review call returns. Its title holds the label of the call.
function findingOf(label) {
  return {
    title: `finding of ${label}`, severity: 'should-fix', kind: 'defect', file: 'a.py', line: 1,
    evidence: { command: '', output: '', source: 'a.py:1' }, fix: `fix of ${label}`,
  }
}

// The fold groups of the stub Record Clerk.
function foldGroups(label) {
  return [{ commits: ['abc1234'], message: `A message of ${label}.`, reason: 'One topic area.' }]
}

// The reply of the stub agent, from the keys of the schema.
function stubReply(call, keys) {
  const report = { did: `Did the task of ${call.label}.`, learned: '', blockers: '' }
  if (keys.includes('passed')) return { passed: true, output: '', report }
  if (keys.includes('commit_notes')) {
    const fold = keys.includes('fold_groups') ? { fold_groups: foldGroups(call.label) } : {}
    return { commit_notes: [{ commit: 'abc1234', note: `A note of ${call.label}.` }], ...fold, report }
  }
  // REVIEW has change_verdict, VERIFICATION has rejected, and FINDINGS has neither.
  if (keys.includes('findings')) {
    const checked = { ...findingOf(call.label), check: 'read', check_note: '' }
    if (keys.includes('change_verdict')) return { findings: [findingOf(call.label)], report }
    if (keys.includes('rejected')) return { findings: [{ ...checked, reviewers: [inspectorOf(call.label)] }], rejected: [], report }
    return { findings: [{ ...checked, reviewers: [call.label] }], report }
  }
  if (keys.includes('verdicts')) {
    const verdict = {
      file: 'a.py', old_text: oldText(call.label), new_text: `new text from ${call.label}`, kind: 'fix', reason: 'r',
      proof: { kind: 'rule' }, inspectors: [inspectorOf(call.label)], analysis: '', error_type: 'docs',
      correctness: 'SAME', cleanliness: 'SAME', take: true, verdict_reason: '',
    }
    return { verdicts: [verdict], out_of_scope: [], missing_work: [], design_findings: [], scope_stale: [], report }
  }
  if (keys.includes('applied')) {
    return { applied: [{ file: 'a.py', crew: 'c', summary: 's' }], not_applied: [], metrics_before: {}, metrics_after: {}, report }
  }
  // The old_text holds the label of the call, so no default edit is a duplicate of another.
  return { edits: [{ file: 'a.py', old_text: `edit of ${call.label}` }], out_of_scope: [], missing_work: [], design_findings: [], report }
}

// The default reply of the stub agent, with the report fields of report in place of the default ones.
function withReport(call, keys, report) {
  const reply = stubReply(call, keys)
  return { ...reply, report: { ...reply.report, ...report } }
}

// A text of length characters that starts with start.
function long(start, length) {
  return start.padEnd(length, 'x')
}

// Run the workflow once with stub hooks.
// stub.reply(call, keys) can give a reply in place of the default one.
// stub.fail(call) returns true for a call that throws.
// stub.none(call) returns true for a call that returns nothing.
// stub.turns(call) gives the number of event-loop turns that a call takes. The default is 1.
// Each call records its schema, and a start number and an end number from one counter.
async function runWorkflow(args, stub = {}) {
  const text = fs.readFileSync(WORKFLOW, 'utf8').replace('export const meta', 'const meta')
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
  const workflow = new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'phase', 'log', text)
  const calls = []
  const logs = []
  let counter = 0

  async function agent(prompt, options) {
    const call = {
      label: options.label, agentType: options.agentType || 'default', model: options.model, effort: options.effort,
      prompt, schema: options.schema, start: ++counter, end: null,
    }
    calls.push(call)
    // At least one turn of the event loop, so calls that start together are in flight together.
    const turns = stub.turns ? stub.turns(call) : 1
    for (let turn = 0; turn < turns; turn++) await new Promise(resolve => setImmediate(resolve))
    call.end = ++counter
    if (stub.fail && stub.fail(call)) throw new Error(`stub failure of ${call.label}`)
    if (stub.none && stub.none(call)) return null
    const keys = Object.keys(options.schema.properties)
    const custom = stub.reply && stub.reply(call, keys)
    return custom || stubReply(call, keys)
  }

  function parallel(thunks) {
    return Promise.all(thunks.map(thunk => (async () => thunk())().catch(() => null)))
  }

  function pipeline(items, ...stages) {
    return Promise.all(items.map(async (item, index) => {
      let value = item
      try {
        for (const stage of stages) value = await stage(value, item, index)
      } catch (error) {
        return null
      }
      return value
    }))
  }

  let result = null
  let error = null
  try {
    result = await workflow(args, agent, parallel, pipeline, () => {}, message => logs.push(message))
  } catch (thrown) {
    error = thrown
  }
  return { result, error, calls, logs }
}

function labels(calls) {
  return calls.map(call => call.label)
}

function count(calls, label) {
  return calls.filter(call => call.label === label).length
}

function show(value) {
  return JSON.stringify(value)
}

// Each check of a case adds a problem when its condition is false.
function ran(check, run) {
  check(!run.error, `the workflow throws: ${run.error && run.error.message}`)
  return !run.error
}

async function guards(check) {
  const throwing = [
    ['no diffLines', { ...BASE, diffFile: '/q/change.diff', scopeFile: '/q/scope.md', workers: workers(9) }, ['qc needs diffLines']],
    ['501 lines in 2 files', oneDiff({ diffLines: 501, diffFiles: 2, workers: workers(9) }), ['The diff has 501 changed lines']],
    ['a second part of 550 lines in 3 files', { ...BASE, parts: [part(1, 300, 2), part(2, 550, 3)], workers: workers(9) },
      ['550 changed lines', 'Part: /q/parts/02/change.diff']],
    // 7 workers fit a shift without the Wiring Inspectors, so only a refusal of readability throws.
    ['readability in without', oneDiff({ without: ['readability'], workers: workers(7) }), ['readability', 'without']],
    ['9 inspectors for a shift of 10', oneDiff({ survey: SURVEY.survey, workers: workers(9) }),
      ['args.workers.inspector must list 10 workers for this shift, got 9']],
    ['history mode with no commitsFile', history({ commitsFile: undefined }), ['qc needs commitsFile and scopeFile for mode history.']],
    ['history mode with no scopeFile', history({ scopeFile: undefined }), ['qc needs commitsFile and scopeFile for mode history.']],
    ['history mode with 2 inspectors', history({ workers: { inspector: [CLERK, '/state/personnel/qc/INSPECTOR-2.md'] } }),
      ['args.workers.inspector must list 1 workers for this shift, got 2']],
    // 9 workers are one too few for a normal shift with commitsFile, so only the check of review mode gives this text.
    ['review mode with commitsFile', oneDiff({ mode: 'review', workers: workers(9), commitsFile: SURVEY.commitsFile }), [REVIEW_REFUSAL]],
    ['review mode with green', oneDiff({ mode: 'review', workers: workers(9), green: GREEN_COMMAND }), [REVIEW_REFUSAL]],
  ]
  for (const [name, args, texts] of throwing) {
    const run = await runWorkflow(args)
    if (!run.error) {
      check(false, `${name}: the workflow does not throw`)
      continue
    }
    for (const text of texts) check(run.error.message.includes(text), `${name}: the message does not hold "${text}": ${run.error.message}`)
    check(run.calls.length === 0, `${name}: ${run.calls.length} agent calls ran before the throw`)
  }
  const big = await runWorkflow(oneDiff({ diffLines: 900, diffFiles: 1, workers: workers(9) }))
  check(!big.error, `a diff of 900 lines in 1 file throws: ${big.error && big.error.message}`)
  // A part can hold a code file with its test file up to 500 lines.
  const pair = await runWorkflow(oneDiff({ diffLines: 500, diffFiles: 2, workers: workers(9) }))
  check(!pair.error, `a diff of 500 lines in 2 files throws: ${pair.error && pair.error.message}`)
}

async function single(check) {
  const run = await runWorkflow(oneDiff({ workers: workers(9) }))
  if (!ran(check, run)) return
  const inspectors = run.calls.filter(call => call.agentType === 'binc:inspector')
  const judges = run.calls.filter(isJudge)
  const merges = run.calls.filter(isMerge)
  check(inspectors.length === 9, `9 inspector calls expected, got ${inspectors.length}: ${show(labels(inspectors))}`)
  check(judges.length === 4, `4 judging calls expected, got ${judges.length}: ${show(labels(judges))}`)
  check(show(labels(merges)) === show([MERGE_LABEL]), `one merge "${MERGE_LABEL}" expected, got ${show(labels(merges))}`)
  // The crew Parts Clerks also starts with "Part", so match the prefix of a part.
  const prefixed = labels(run.calls).filter(label => /^Part \d+: /.test(label))
  check(prefixed.length === 0, `labels start with the prefix of a part: ${show(prefixed)}`)
  for (const merge of merges) {
    const busy = inFlight(run.calls, merge)
    check(busy.length === 0, `calls are in flight when the merge starts: ${show(labels(busy))}`)
  }
  const result = run.result || {}
  check(Array.isArray(result.applied), `the result has no applied list: keys ${show(Object.keys(result))}`)
  check(Array.isArray(result.worker_reports), `the result has no worker_reports list: keys ${show(Object.keys(result))}`)
  check(!('shifts' in result), 'the result of one diff has shifts')
}

async function branch(check) {
  const run = await runWorkflow(oneDiff({ ...SURVEY, workers: workers(11) }))
  if (!ran(check, run)) return
  for (const label of ['Surveyor', 'Record Clerk', 'Chief Inspector: Surveyors']) {
    check(count(run.calls, label) === 1, `the label "${label}" ran ${count(run.calls, label)} times, not once`)
  }
  const notes = (run.result || {}).commit_notes
  check(Array.isArray(notes) && notes.length === 1, `the result does not have the one commit note of the Record Clerk: ${show(notes)}`)
  const folds = (run.result || {}).fold_groups
  check(show(folds) === show(foldGroups('Record Clerk')), `the result has the fold_groups ${show(folds)}, not those of the Record Clerk`)
}

async function historyMode(check) {
  const run = await runWorkflow(history({ models: { ...MODELS, 'inspector:history': { model: 'haiku', effort: 'low' } } }))
  if (!ran(check, run)) return
  check(run.calls.length === 1, `one call expected, got ${run.calls.length}: ${show(labels(run.calls))}`)
  const chiefs = labels(run.calls).filter(label => label.startsWith('Chief Inspector'))
  check(chiefs.length === 0, `a Chief Inspector ran in history mode: ${show(chiefs)}`)
  const clerk = run.calls.find(call => call.label === 'Record Clerk')
  if (!clerk) {
    check(false, `no call has the label "Record Clerk": ${show(labels(run.calls))}`)
  } else {
    check(clerk.agentType === 'binc:inspector', `the Record Clerk runs as ${clerk.agentType}, not binc:inspector`)
    check(clerk.model === 'haiku' && clerk.effort === 'low',
      `the Record Clerk runs on ${clerk.model}, ${clerk.effort}, not haiku, low from inspector:history`)
    for (const text of [CLERK, '/q/scope.md', SURVEY.commitsFile]) {
      check(clerk.prompt.includes(text), `the prompt of the Record Clerk does not hold "${text}"`)
    }
  }
  const result = run.result || {}
  check(show(result.fold_groups) === show(foldGroups('Record Clerk')), `the result has the fold_groups ${show(result.fold_groups)}, not those of the Record Clerk`)
  check(Array.isArray(result.commit_notes) && result.commit_notes.length === 1, `the result does not have the one commit note of the Record Clerk: ${show(result.commit_notes)}`)
  check(!('applied' in result), `the result of history mode has an applied key: keys ${show(Object.keys(result))}`)
  const reports = result.worker_reports || []
  check(reports.length === 1 && reports[0].worker === CLERK && reports[0].label === 'Record Clerk',
    `worker_reports is ${show(reports)}, not the one entry of the Record Clerk`)
  check(show(result.workers_not_run) === show([]), `workers_not_run is ${show(result.workers_not_run)}, not empty`)
}

async function planMode(check) {
  const run = await runWorkflow(oneDiff({ mode: 'plan', workers: workers(3) }))
  if (!ran(check, run)) return
  const lines = run.calls.filter(call => /^Line Inspector \d+$/.test(call.label))
  const judges = run.calls.filter(isJudge)
  check(lines.length === 3, `3 Line Inspector calls expected, got ${lines.length}`)
  check(show(labels(judges)) === show(['Chief Inspector: Line Inspectors']),
    `one judging call of the Line Inspectors expected, got ${show(labels(judges))}`)
  const other = run.calls.filter(call => !/^Line Inspector \d+$/.test(call.label) && !call.label.startsWith('Chief Inspector: '))
  check(other.length === 0, `a specialty crew ran in plan mode: ${show(labels(other))}`)
}

async function retry(check) {
  let failed = null
  const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
    fail: call => {
      if (failed || call.agentType !== 'binc:chief-inspector') return false
      failed = call.label
      return true
    },
  })
  if (!ran(check, run)) return
  if (!failed) {
    check(false, 'no call ran with the agent type binc:chief-inspector')
    return
  }
  const again = run.calls.filter(call => call.label === failed)
  check(again.length === 2, `"${failed}" ran ${again.length} times, not twice`)
  check(again.every(call => call.agentType === 'binc:chief-inspector'),
    `the calls of "${failed}" have the agent types ${show(again.map(call => call.agentType))}`)
}

async function partsOrder(check) {
  const run = await runWorkflow(twoParts({ ...SURVEY, workers: workers(11) }))
  if (!ran(check, run)) return
  const calls = run.calls
  const merges = calls.filter(isMerge).sort((a, b) => a.start - b.start)
  check(show(labels(merges)) === show([`Part 1: ${MERGE_LABEL}`, `Part 2: ${MERGE_LABEL}`]),
    `the merges start in the order ${show(labels(merges))}, not Part 1, Part 2`)
  if (merges.length) {
    const late = calls.filter(call => !isMerge(call) && call.start > merges[0].start)
    check(late.length === 0, `calls start after the first merge starts: ${show(labels(late))}`)
  }
  const reviewOne = calls.filter(call => call.label.startsWith('Part 1: ') && !isMerge(call))
  const reviewTwo = calls.filter(call => call.label.startsWith('Part 2: ') && !isMerge(call))
  if (reviewOne.length && reviewTwo.length) {
    const lastEndOne = Math.max(...reviewOne.map(call => call.end === null ? Infinity : call.end))
    const firstStartTwo = Math.min(...reviewTwo.map(call => call.start))
    check(firstStartTwo < lastEndOne,
      `the first call of part 2 starts at ${firstStartTwo}, after the last review call of part 1 ends at ${lastEndOne}`)
  } else {
    check(false, `the review calls of a part are missing: part 1 has ${reviewOne.length}, part 2 has ${reviewTwo.length}`)
  }
  for (const merge of merges) {
    const busy = inFlight(calls, merge)
    check(busy.length === 0, `calls are in flight when "${merge.label}" starts: ${show(labels(busy))}`)
  }
  for (const label of ['Part 1: Surveyor', 'Part 1: Record Clerk']) {
    check(count(calls, label) === 1, `the label "${label}" ran ${count(calls, label)} times, not once`)
  }
  const extra = labels(calls).filter(label => label.startsWith('Part 2: Surveyor') || label.startsWith('Part 2: Record Clerk'))
  check(extra.length === 0, `the Surveyor or the Record Clerk ran in part 2: ${show(extra)}`)
  const shifts = (run.result || {}).shifts
  const files = Array.isArray(shifts) ? shifts.map(shift => shift.diffFile) : shifts
  check(show(files) === show(['/q/parts/01/change.diff', '/q/parts/02/change.diff']),
    `shifts does not hold the two parts in order: ${show(files)}`)
}

async function sameFile(check) {
  const stale = { file: 'a.py', crew: 'Line Inspectors', summary: 'The old_text no longer matches.', reason: 'The merge of part 1 changed a.py.' }
  const run = await runWorkflow(twoParts({ without: ['docs', 'reuse'], workers: workers(5) }), {
    reply: (call, keys) => call.label === `Part 2: ${MERGE_LABEL}` && keys.includes('applied')
      ? { applied: [], not_applied: [stale], metrics_before: {}, metrics_after: {}, report: { did: 'Merged part 2.', learned: '', blockers: '' } }
      : null,
  })
  if (!ran(check, run)) return
  const first = run.calls.find(call => call.label === `Part 1: ${MERGE_LABEL}`)
  const second = run.calls.find(call => call.label === `Part 2: ${MERGE_LABEL}`)
  if (!first || !second) {
    check(false, `the merge of each part did not run: ${show(labels(run.calls.filter(isMerge)))}`)
    return
  }
  check(first.end !== null && second.start > first.end,
    `the merge of part 2 starts at ${second.start}, before the merge of part 1 ends at ${first.end}`)
  const ownEdit = oldText('Part 2: Chief Inspector: Line Inspectors')
  const earlierEdit = oldText('Part 1: Chief Inspector: Line Inspectors')
  check(second.prompt.includes(ownEdit), `the merge prompt of part 2 does not hold its edit of a.py ("${ownEdit}")`)
  check(!second.prompt.includes(earlierEdit), `the merge prompt of part 2 holds the edit of part 1 ("${earlierEdit}")`)
  const shifts = (run.result || {}).shifts || []
  const two = shifts[1] || {}
  check(show(two.not_applied) === show([stale]), `shifts[1].not_applied is ${show(two.not_applied)}, not the edit of a.py`)
  check(show(two.applied) === show([]), `shifts[1].applied is ${show(two.applied)}, not empty`)
  const chiefs = (run.result || {}).worker_reports || []
  const chief = number => chiefs.find(entry => entry.role === 'chief-inspector' && entry.part === number)
  check(chief(1) && chief(1).applied === 1, `the Chief Inspector's report of part 1 is ${show(chief(1))}, not applied: 1`)
  check(chief(2) && chief(2).applied === 0, `the Chief Inspector's report of part 2 is ${show(chief(2))}, not applied: 0`)
}

async function lostReview(check) {
  const report = { did: 'Judged a crew.', learned: '', blockers: '' }
  const run = await runWorkflow(twoParts({ workers: workers(9) }), {
    reply: (call, keys) => call.label.startsWith('Part 2: ') && keys.includes('verdicts')
      ? { out_of_scope: [], missing_work: [], report }
      : null,
  })
  if (!run.error) {
    check(false, 'the workflow does not throw when the review of part 2 is lost')
  } else {
    const message = run.error.message
    check(message.includes('Part 2'), `the message does not name Part 2: ${message}`)
    check(message.includes('no merge ran'), `the message does not hold "no merge ran": ${message}`)
    check(!message.includes('Part 1'), `the message names Part 1, whose review is not lost: ${message}`)
  }
  const merges = run.calls.filter(isMerge)
  check(merges.length === 0, `a merge ran when a review was lost: ${show(labels(merges))}`)
}

// Check the model and the effort of each call that expect(call) names. expect returns
// [model, effort], or null for a call that the check skips.
function checkModels(check, name, calls, expect) {
  for (const call of calls) {
    const want = expect(call)
    if (!want) continue
    check(call.model === want[0] && call.effort === want[1],
      `${name}: "${call.label}" (${call.agentType}) runs on ${call.model}, ${call.effort}, not ${want[0]}, ${want[1]}`)
  }
}

async function crewModel(check) {
  const isLabeller = call => /^Labellers \d+$/.test(call.label)
  const isChief = call => call.label.startsWith('Chief Inspector')

  // The first call of Labellers 1 throws, so its retry must keep the model of the crew.
  let failed = false
  const first = await runWorkflow(oneDiff({ ...SURVEY, workers: workers(11),
    models: { ...MODELS, 'inspector:docs': { model: 'haiku' } } }), {
    fail: call => {
      if (failed || call.label !== 'Labellers 1') return false
      failed = true
      return true
    },
  })
  if (ran(check, first)) {
    const labellers = first.calls.filter(isLabeller)
    check(labellers.length === 3, `run 1: 3 Labellers calls expected (one retry), got ${labellers.length}`)
    checkModels(check, 'run 1', first.calls, call => {
      if (isChief(call)) return ['opus', 'high']
      return isLabeller(call) ? ['haiku', 'medium'] : ['sonnet', 'medium']
    })
  }

  const second = await runWorkflow(oneDiff({ ...SURVEY, workers: workers(11),
    models: { ...MODELS, 'inspector:history': { model: 'haiku', effort: 'low' }, 'inspector:line': { effort: 'high' },
      'inspector:survey': { model: 'haiku' } } }))
  if (ran(check, second)) {
    check(count(second.calls, 'Record Clerk') === 1, `run 2: the Record Clerk ran ${count(second.calls, 'Record Clerk')} times`)
    checkModels(check, 'run 2', second.calls, call => {
      if (isChief(call)) return ['opus', 'high']
      if (call.label === 'Record Clerk') return ['haiku', 'low']
      if (call.label === 'Surveyor') return ['haiku', 'medium']
      if (/^Line Inspector \d+$/.test(call.label)) return ['sonnet', 'high']
      return ['sonnet', 'medium']
    })
  }

  const third = await runWorkflow(oneDiff({ workers: workers(9), models: MODELS }))
  if (ran(check, third)) {
    check(third.calls.filter(isLabeller).length === 2, `run 3: 2 Labellers calls expected, got ${third.calls.filter(isLabeller).length}`)
    checkModels(check, 'run 3', third.calls, call => isChief(call) ? ['opus', 'high'] : ['sonnet', 'medium'])
  }
}

async function crewUnknown(check) {
  const wrong = await runWorkflow(oneDiff({ workers: workers(9), models: { ...MODELS, 'inspector:doc': { model: 'haiku' } } }))
  if (!wrong.error) {
    check(false, 'the workflow does not throw for the key inspector:doc')
  } else {
    const message = wrong.error.message
    check(message.includes('inspector:doc'), `the message does not name the key inspector:doc: ${message}`)
    for (const key of ['docs', 'survey', 'history']) {
      check(message.includes(key), `the message does not list the crew key ${key}: ${message}`)
    }
    check(wrong.calls.length === 0, `${wrong.calls.length} agent calls ran before the throw`)
  }
  // Each crew key is valid, also for a crew that does not work in this shift.
  const valid = await runWorkflow(oneDiff({ mode: 'plan', workers: workers(3), models: { ...MODELS,
    'inspector:docs': { model: 'haiku' }, 'inspector:line': { effort: 'low' }, 'inspector:survey': { model: 'haiku' },
    'inspector:history': { model: 'haiku' }, 'inspector:firmware': { model: 'haiku' } } }))
  check(!valid.error, `a run in plan mode with a key of each crew throws: ${valid.error && valid.error.message}`)
}

function chiefEntry(run) {
  return ((run.result || {}).worker_reports || []).find(entry => entry.role === 'chief-inspector')
}

// The record of the Chief Inspector is the summary of its merge call, or with no merge the report of one judging call.
async function chiefSummary(check) {
  const lesson = call => `Lesson of ${call.label}.`
  const fact = call => ({ claim: `Fact of ${call.label}.`, source: { ref: 'a.py:1' } })

  const first = await runWorkflow(oneDiff({ workers: workers(9) }), {
    reply: (call, keys) => {
      if (keys.includes('verdicts')) return withReport(call, keys, { learned: lesson(call), blockers: `Blocker of ${call.label}.`, facts: [fact(call)] })
      if (keys.includes('applied')) return withReport(call, keys, { did: 'Summary of the shift.', learned: 'One lesson of the shift.' })
      return null
    },
  })
  if (ran(check, first)) {
    const judges = first.calls.filter(isJudge)
    const entry = chiefEntry(first)
    const report = (entry || {}).report || {}
    check(entry, 'run 1: worker_reports has no entry of the Chief Inspector')
    check(report.did === 'Summary of the shift.', `run 1: the did of the Chief Inspector is ${show(report.did)}, not the did of the merge call`)
    check(report.learned === 'One lesson of the shift.', `run 1: the learned of the Chief Inspector is ${show(report.learned)}, not the learned of the merge call`)
    check(report.blockers === '', `run 1: the blockers of the Chief Inspector are ${show(report.blockers)}, not the empty blockers of the merge call`)
    const claims = (report.facts || []).map(item => item.claim)
    check(claims.length === 4 && judges.every(call => claims.includes(fact(call).claim)),
      `run 1: the facts of the Chief Inspector are ${show(claims)}, not the fact of each of the 4 judging calls`)
    const merge = first.calls.find(isMerge)
    if (!merge) {
      check(false, `run 1: no merge call ran: ${show(labels(first.calls))}`)
    } else {
      for (const call of judges) check(merge.prompt.includes(lesson(call)), `run 1: the merge prompt does not hold the lesson of "${call.label}"`)
      check(merge.prompt.includes(`at most ${REPORT_LIMIT} characters`), `run 1: the merge prompt does not hold "at most ${REPORT_LIMIT} characters"`)
    }
  }

  const texts = { did: 'Summary of the shift.', learned: 'One lesson of the shift.', blockers: 'One blocker of the shift.' }
  const second = await runWorkflow(oneDiff({ workers: workers(9) }), {
    reply: (call, keys) => keys.includes('applied')
      ? withReport(call, keys, Object.fromEntries(Object.entries(texts).map(([key, start]) => [key, long(start, 1000)])))
      : null,
  })
  if (ran(check, second)) {
    const report = (chiefEntry(second) || {}).report || {}
    for (const [key, start] of Object.entries(texts)) {
      const value = report[key] || ''
      check(value.length === REPORT_LIMIT && value.startsWith(start),
        `run 2: the ${key} of the Chief Inspector has ${value.length} characters and starts with ${show(value.slice(0, 30))}, not ${REPORT_LIMIT} characters of the merge report`)
    }
  }

  const third = await runWorkflow(oneDiff({ workers: workers(9) }), {
    reply: (call, keys) => {
      if (!keys.includes('verdicts')) return null
      const reply = withReport(call, keys, { learned: long(lesson(call), 1000) })
      return { ...reply, verdicts: reply.verdicts.map(verdict => ({ ...verdict, take: false })) }
    },
  })
  if (ran(check, third)) {
    const merges = third.calls.filter(isMerge)
    check(merges.length === 0, `run 3: a merge ran with no edit taken: ${show(labels(merges))}`)
    const learned = ((chiefEntry(third) || {}).report || {}).learned || ''
    const judges = third.calls.filter(isJudge)
    const starts = judges.filter(call => learned.startsWith(lesson(call)))
    const held = judges.filter(call => learned.includes(lesson(call)))
    check(learned.length === REPORT_LIMIT && starts.length === 1 && held.length === 1,
      `run 3: the learned of the Chief Inspector has ${learned.length} characters and holds the lessons of ${show(labels(held))}, not ${REPORT_LIMIT} characters with the lesson of one judging call`)
  }
}

// The report texts of a worker in the report-limit case: did and blockers of 400 characters, learned of 1000.
function longTexts(label) {
  return { did: long(`Did ${label}.`, 400), learned: long(`Lesson of ${label}.`, 1000), blockers: long(`Blocker of ${label}.`, 400) }
}

// The fact of each Inspector and of the Record Clerk in the report-limit case.
function labelFact(label) {
  return { claim: `Fact of ${label}.`, source: { ref: 'a.py:1' } }
}

// Each did, learned, and blockers text of each worker report is cut to the first REPORT_LIMIT characters.
// The facts of an Inspector and of the Record Clerk stay.
async function reportLimit(check) {
  const reply = (call, keys) => withReport(call, keys, { ...longTexts(call.label), facts: [labelFact(call.label)] })
  const runs = [
    ['run 1', oneDiff({ ...SURVEY, workers: workers(11) }), 11],
    ['run 2', history(), 1],
  ]
  for (const [name, args, expected] of runs) {
    const run = await runWorkflow(args, { reply })
    if (!ran(check, run)) continue
    const entries = (run.result || {}).worker_reports || []
    const inspectors = entries.filter(entry => entry.role === 'inspector')
    check(inspectors.length === expected, `${name}: ${inspectors.length} entries with the role inspector, not ${expected}`)
    for (const entry of entries) {
      const report = entry.report || {}
      // The texts of the Chief Inspector's report are those of its merge call.
      const texts = longTexts(entry.role === 'chief-inspector' ? MERGE_LABEL : entry.label)
      for (const key of ['did', 'learned', 'blockers']) {
        const value = String(report[key])
        check(value === texts[key].slice(0, REPORT_LIMIT),
          `${name}: the ${key} of "${entry.label}" has ${value.length} characters and starts with ${show(value.slice(0, 30))}, not the first ${REPORT_LIMIT} characters of its report`)
      }
      if (entry.role === 'inspector') {
        check(show(report.facts) === show([labelFact(entry.label)]),
          `${name}: the facts of "${entry.label}" are ${show(report.facts)}, not the one fact of its report`)
      }
    }
  }
}

// Two path groups of the stub Record Clerk, in a new order.
const REORDER = [
  { commits: ['abc2345', 'abc4567'], message: 'Add the a files.', reason: 'Topic a.', paths: ['a'] },
  { commits: ['abc1234', 'abc3456'], message: 'Add the b files.', reason: 'Topic b.', paths: ['b', 'ab.txt'] },
]

// The result of a shift gives reorder_groups only when the Record Clerk returns them.
async function reorderGroups(check) {
  // The stub replies with the schema keys, so it returns reorder_groups only when the schema has it.
  const reply = (call, keys) => keys.includes('commit_notes') && keys.includes('reorder_groups')
    ? { ...stubReply(call, keys), reorder_groups: REORDER }
    : null
  const shifts = [
    ['a history shift', history()],
    ['a shift with commitsFile', oneDiff({ ...SURVEY, workers: workers(11) })],
  ]
  for (const [name, args] of shifts) {
    const run = await runWorkflow(args, { reply })
    if (ran(check, run)) {
      const result = run.result || {}
      check(show(result.reorder_groups) === show(REORDER),
        `${name}: the result has the reorder_groups ${show(result.reorder_groups)}, not the two groups of the Record Clerk`)
      check(show(result.fold_groups) === show(foldGroups('Record Clerk')),
        `${name}: the result has the fold_groups ${show(result.fold_groups)}, not those of the Record Clerk`)
    }
    const empty = await runWorkflow(args, { reply: (call, keys) => keys.includes('reorder_groups')
      ? { ...stubReply(call, keys), reorder_groups: [] }
      : null })
    if (ran(check, empty)) {
      check(!Object.keys(empty.result || {}).includes('reorder_groups'),
        `${name}: the Record Clerk returns an empty reorder_groups, and the result has the key reorder_groups`)
    }
    const plain = await runWorkflow(args)
    if (ran(check, plain)) {
      const keys = Object.keys(plain.result || {})
      check(!keys.includes('reorder_groups'),
        `${name}: the Record Clerk returns no reorder_groups, and the result has the key reorder_groups: keys ${show(keys)}`)
    }
  }
}

// The end of the Green call. A call that did not end when the workflow returned ends after each other call.
function greenEnd(green) {
  return green.end === null ? Infinity : green.end
}

// Each judging call starts after the Green call ends.
function judgedAfterGreen(check, name, judges, green) {
  check(green.end !== null, `${name}: the workflow returns before the Green call ends`)
  const early = judges.filter(call => call.start < greenEnd(green))
  check(early.length === 0,
    `${name}: judging calls start before the Green call ends at ${green.end}: ${show(early.map(call => `${call.label} at ${call.start}`))}`)
}

// The Green call runs while the Inspectors review. Each judging call waits for it, and a failed Green judges and applies nothing,
// in a single run and in each part of a split run.
async function greenGate(check) {
  const args = () => ({ workers: workers(9), green: GREEN_COMMAND })
  const turns = call => isGreen(call) ? GREEN_TURNS : 1
  const greenOf = run => (run.result || {}).green

  // A passing Green with an output that is not empty, so the result shows that the output passes through.
  const passing = (call, keys) => keys.includes('passed') ? { ...stubReply(call, keys), output: 'PASS y' } : null
  const first = await runWorkflow(oneDiff(args()), { turns, reply: passing })
  if (ran(check, first)) {
    const greens = first.calls.filter(isGreen)
    check(show(labels(greens)) === show([GREEN_LABEL]), `run 1: one call "${GREEN_LABEL}" expected, got ${show(labels(greens))}`)
    const green = greens[0]
    if (green) {
      check(green.agentType === 'binc:chief-inspector', `run 1: the Green call runs as ${green.agentType}, not binc:chief-inspector`)
      check(green.prompt.includes(GREEN_COMMAND), `run 1: the prompt of the Green call does not hold "${GREEN_COMMAND}"`)
      const inspectors = first.calls.filter(call => call.agentType === 'binc:inspector')
      check(inspectors.some(call => call.start < greenEnd(green)),
        `run 1: no Inspector call starts before the Green call ends at ${green.end}, so the review does not run while Green runs`)
      const firstEnd = Math.min(...inspectors.map(call => call.end === null ? Infinity : call.end))
      check(green.start < firstEnd, `run 1: the Green call starts at ${green.start}, after the first Inspector call ends at ${firstEnd}`)
      const judges = first.calls.filter(isJudge)
      check(judges.length === 4, `run 1: 4 judging calls expected, got ${judges.length}: ${show(labels(judges))}`)
      judgedAfterGreen(check, 'run 1', judges, green)
    }
    check((greenOf(first) || {}).passed === true, `run 1: the result holds green ${show(greenOf(first))}, not green.passed true`)
    check((greenOf(first) || {}).output === 'PASS y', `run 1: the result holds green ${show(greenOf(first))}, not the output "PASS y" of the Green call`)
  }

  const failing = (call, keys) => keys.includes('passed') ? { ...stubReply(call, keys), passed: false, output: 'FAIL x' } : null
  const second = await runWorkflow(oneDiff(args()), { turns, reply: failing })
  if (ran(check, second)) {
    const judges = second.calls.filter(isJudge)
    const merges = second.calls.filter(isMerge)
    check(judges.length === 0 && merges.length === 0,
      `run 2: Green failed, and judging or merge calls ran: ${show(labels([...judges, ...merges]))}`)
    const green = greenOf(second) || {}
    check(green.passed === false && green.output === 'FAIL x' && show(Object.keys(green).sort()) === show(['output', 'passed']),
      `run 2: the result holds green ${show(greenOf(second))}, not {passed: false, output: "FAIL x"}`)
    const result = second.result || {}
    check(show(result.applied) === show([]), `run 2: the result holds applied ${show(result.applied)}, not an empty list`)
    const reports = result.worker_reports || []
    const inspectors = reports.filter(entry => entry.role === 'inspector')
    check(inspectors.length === 9, `run 2: ${inspectors.length} entries with the role inspector, not 9`)
    const judged = inspectors.filter(entry => show(entry.metrics) !== show({}))
    check(judged.length === 0, `run 2: Inspector entries have metrics, but nobody judged their edits: ${show(judged.map(entry => [entry.label, entry.metrics]))}`)
    const chiefs = reports.filter(entry => entry.role === 'chief-inspector')
    check(chiefs.length === 1, `run 2: ${chiefs.length} entries with the role chief-inspector, not 1`)
    const lines = second.logs.filter(line => line === GREEN_FAILED)
    check(lines.length === 1, `run 2: the log line "${GREEN_FAILED}" occurs ${lines.length} times, not once: ${show(second.logs)}`)
  }

  const third = await runWorkflow(oneDiff(args()), { turns, fail: isGreen })
  if (ran(check, third)) {
    const judges = third.calls.filter(isJudge)
    check(judges.length === 0, `run 3: the Green call threw, and judging calls ran: ${show(labels(judges))}`)
    const green = greenOf(third) || {}
    check(green.passed === false && green.output === GREEN_NOTHING,
      `run 3: the result holds green ${show(greenOf(third))}, not passed false with the output "${GREEN_NOTHING}"`)
    const errors = third.logs.filter(line => line.includes('stub failure of Chief Inspector: Green'))
    check(errors.length === 2, `run 3: the log holds the error of the Green call ${errors.length} times, not 2 (the first try and the retry): ${show(third.logs)}`)
  }

  const fourth = await runWorkflow(twoParts(args()), { turns })
  if (ran(check, fourth)) {
    const greens = fourth.calls.filter(isGreen)
    check(show(labels(greens)) === show([GREEN_LABEL]), `run 4: one call "${GREEN_LABEL}" with no part prefix expected, got ${show(labels(greens))}`)
    if (greens.length) {
      for (const number of [1, 2]) {
        const judges = fourth.calls.filter(call => isJudge(call) && call.label.startsWith(`Part ${number}: `))
        check(judges.length > 0, `run 4: part ${number} has no judging call`)
        judgedAfterGreen(check, `run 4, part ${number}`, judges, greens[0])
      }
    }
    const result = fourth.result || {}
    check((result.green || {}).passed === true, `run 4: the result holds green ${show(result.green)}, not green.passed true`)
    check(Array.isArray(result.shifts) && result.shifts.length === 2, `run 4: the result does not hold shifts with 2 entries: ${show(Object.keys(result))}`)
  }

  const fifth = await runWorkflow(oneDiff({ workers: workers(9) }))
  if (ran(check, fifth)) {
    const greens = fifth.calls.filter(isGreen)
    check(greens.length === 0, `run 5: a Green call ran with no green argument: ${show(labels(greens))}`)
    check(!('green' in (fifth.result || {})), 'run 5: the result of a run with no green argument has the key green')
  }

  const sixth = await runWorkflow(twoParts(args()), { turns, reply: failing })
  if (ran(check, sixth)) {
    for (const number of [1, 2]) {
      const own = sixth.calls.filter(call => call.label.startsWith(`Part ${number}: `))
      check(own.some(call => call.agentType === 'binc:inspector'), `run 6: part ${number} has no Inspector call`)
      const judging = own.filter(call => isJudge(call) || isMerge(call))
      check(judging.length === 0, `run 6: Green failed, and part ${number} has judging or merge calls: ${show(labels(judging))}`)
    }
    const result = sixth.result || {}
    const green = result.green || {}
    check(green.passed === false && green.output === 'FAIL x',
      `run 6: the result holds green ${show(result.green)}, not {passed: false, output: "FAIL x"}`)
    const shifts = Array.isArray(result.shifts) ? result.shifts : []
    check(shifts.length === 2, `run 6: the result does not hold shifts with 2 entries: ${show(Object.keys(result))}`)
    shifts.forEach((shift, index) => check(show(shift.applied) === show([]),
      `run 6: shift ${index + 1} holds applied ${show(shift.applied)}, not an empty list`))
    const inspectors = (result.worker_reports || []).filter(entry => entry.role === 'inspector')
    for (const number of [1, 2]) {
      check(inspectors.some(entry => entry.part === number), `run 6: no entry with the role inspector has part ${number}`)
    }
    const judged = inspectors.filter(entry => show(entry.metrics) !== show({}))
    check(judged.length === 0, `run 6: Inspector entries have metrics, but nobody judged their edits: ${show(judged.map(entry => [entry.part, entry.label, entry.metrics]))}`)
    const lines = sixth.logs.filter(line => line === GREEN_FAILED)
    check(lines.length === 1, `run 6: the log line "${GREEN_FAILED}" occurs ${lines.length} times, not once: ${show(sixth.logs)}`)
  }

  // The Green call returns nothing on the first try and on the retry, and throws no error.
  const seventh = await runWorkflow(oneDiff(args()), { turns, none: isGreen })
  if (ran(check, seventh)) {
    const judging = seventh.calls.filter(call => isJudge(call) || isMerge(call))
    check(judging.length === 0, `run 7: the Green call returned nothing, and judging or merge calls ran: ${show(labels(judging))}`)
    const green = greenOf(seventh) || {}
    check(green.passed === false && green.output === GREEN_NOTHING,
      `run 7: the result holds green ${show(greenOf(seventh))}, not passed false with the output "${GREEN_NOTHING}"`)
    const lines = seventh.logs.filter(line => line === GREEN_FAILED)
    check(lines.length === 1, `run 7: the log line "${GREEN_FAILED}" occurs ${lines.length} times, not once: ${show(seventh.logs)}`)
    const crashes = seventh.logs.filter(line => line.includes('of null'))
    check(crashes.length === 0, `run 7: no call threw, but the log holds an error from a read of the null reply: ${show(crashes)}`)
  }
}

// The edit that each Inspector of the dedupe case proposes.
const SHARED = { file: 'a.py', old_text: 'x = 1', new_text: 'SHARED-FIX' }
// The Inspectors of each default crew in a shift of 9.
const CREW_LABELS = {
  'Line Inspectors': ['Line Inspector 1', 'Line Inspector 2', 'Line Inspector 3'],
  'Wiring Inspectors': ['Wiring Inspectors 1', 'Wiring Inspectors 2'],
  Labellers: ['Labellers 1', 'Labellers 2'],
  'Parts Clerks': ['Parts Clerks 1', 'Parts Clerks 2'],
}
// Two different fixes of one old_text, each from one Inspector.
const THIRD_FIX = { 'Line Inspector 1': 'A', 'Labellers 1': 'B' }

function ownText(label) {
  return `own text of ${label}`
}

function occurrences(text, part) {
  return text.split(part).length - 1
}

// An edit that several Inspectors propose reaches one judging call, and each of them gets the credit.
async function dedupe(check) {
  const edit = (label, texts) => ({ ...texts, kind: 'fix', reason: `Found by ${label}.`, proof: { kind: 'rule' } })
  const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
    reply: (call, keys) => {
      if (keys.includes('edits')) {
        const edits = [edit(call.label, SHARED), edit(call.label, { file: 'b.py', old_text: ownText(call.label), new_text: '' })]
        if (THIRD_FIX[call.label]) edits.push(edit(call.label, { file: 'c.py', old_text: 'y', new_text: THIRD_FIX[call.label] }))
        return { ...stubReply(call, keys), edits }
      }
      if (!keys.includes('verdicts')) return null
      const reply = stubReply(call, keys)
      const verdicts = [{ ...reply.verdicts[0], take: false }]
      if (call.prompt.includes(SHARED.new_text)) verdicts.push({ ...reply.verdicts[0], ...SHARED, take: true })
      return { ...reply, verdicts }
    },
  })
  if (!ran(check, run)) return
  const judges = run.calls.filter(isJudge)
  check(judges.length === 4, `4 judging calls expected, got ${judges.length}: ${show(labels(judges))}`)
  const shared = judges.map(call => occurrences(call.prompt, SHARED.new_text))
  check(shared.reduce((sum, n) => sum + n, 0) === 1,
    `the edit ${SHARED.new_text} is in the judging prompts ${show(shared)} times, not one time in all of them`)
  const left = run.logs.map(line => line.match(/(\d+) duplicate edits of /)).filter(Boolean)
  const total = left.reduce((sum, match) => sum + Number(match[1]), 0)
  check(total === 8, `the "duplicate edits of" log lines count ${total} edits, not 8: ${show(run.logs)}`)
  for (const call of judges) {
    const crew = call.label.replace(/^.*Chief Inspector: /, '')
    const own = CREW_LABELS[crew] || []
    check(own.length > 0, `the judging call "${call.label}" judges no crew of a default shift`)
    for (const label of own) check(call.prompt.includes(ownText(label)), `the prompt of "${call.label}" does not hold the own edit of ${label}`)
  }
  for (const fix of Object.values(THIRD_FIX)) {
    const holding = judges.filter(call => new RegExp(`"new_text":\\s*"${fix}"`).test(call.prompt))
    check(holding.length === 1, `the new_text ${fix} of c.py is in the judging prompts ${show(labels(holding))}, not in one`)
  }
  const merges = run.calls.filter(isMerge)
  check(merges.length === 1, `one merge expected, got ${show(labels(merges))}`)
  const all = Object.values(CREW_LABELS).flat()
  if (merges.length) {
    const prompt = merges[0].prompt
    check(occurrences(prompt, SHARED.new_text) === 1, `the merge prompt holds ${SHARED.new_text} ${occurrences(prompt, SHARED.new_text)} times, not once`)
    const absent = all.filter(label => !prompt.includes(`"${label}"`))
    check(absent.length === 0, `the inspectors of the merged edit leave out ${show(absent)}`)
  }
  const entries = ((run.result || {}).worker_reports || []).filter(entry => entry.role === 'inspector')
  for (const label of all) {
    const entry = entries.find(item => item.label === label)
    const want = THIRD_FIX[label] ? [1, 3] : [1, 2]
    const got = entry && entry.metrics && entry.metrics.edit_taken
    check(show(got) === show(want), `"${label}" has edit_taken ${show(got)}, not ${show(want)}`)
  }
}

// The judging call of the case dedupe-failed-judge that returns nothing on each try.
const FAILED_JUDGE = 'Chief Inspector: Line Inspectors'

// The last end of the Inspector calls of each crew other than the Line Inspectors: the time that the crew reports.
function otherCrewsReport(calls) {
  return Object.entries(CREW_LABELS).filter(([crew]) => crew !== 'Line Inspectors')
    .map(([crew, own]) => [crew, Math.max(...calls.filter(call => own.includes(call.label)).map(call => call.end === null ? Infinity : call.end))])
}

// Each Inspector proposes the shared edit, and the judging call of the Line Inspectors returns nothing on each try.
// The edit still reaches one judging call that returns, when a crew reports while the failed call runs (ordering A),
// and when a crew reports after it ends (ordering B). In ordering C, each try of that call throws.
async function dedupeFailedJudge(check) {
  const failing = call => call.label === FAILED_JUDGE
  const others = Object.entries(CREW_LABELS).filter(([crew]) => crew !== 'Line Inspectors').flatMap(([, own]) => own)
  const duringFirstTry = (reports, tries) => reports.some(([, end]) => end > tries[0].start && end < tries[0].end)
  const orderings = [
    ['ordering A', 'none', call => failing(call) ? 20 : others.includes(call.label) ? 5 : 1, duringFirstTry, 'reports while the first try runs'],
    ['ordering B', 'none', call => others.includes(call.label) ? 10 : 1,
      (reports, tries) => reports.every(([, end]) => end > tries[1].end), 'reports after the second try ends'],
    ['ordering C', 'fail', call => failing(call) ? 20 : others.includes(call.label) ? 5 : 1, duringFirstTry, 'reports while the first try runs'],
  ]
  for (const [name, hook, turns, timed, when] of orderings) {
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
      turns,
      [hook]: failing,
      reply: (call, keys) => {
        if (keys.includes('edits')) {
          const edits = [{ ...SHARED, kind: 'fix', reason: `Found by ${call.label}.`, proof: { kind: 'rule' } }]
          return { ...stubReply(call, keys), edits }
        }
        if (!keys.includes('verdicts')) return null
        const reply = stubReply(call, keys)
        const verdicts = [{ ...reply.verdicts[0], take: false }]
        if (call.prompt.includes(SHARED.new_text)) verdicts.push({ ...reply.verdicts[0], ...SHARED, take: true })
        return { ...reply, verdicts }
      },
    })
    if (!ran(check, run)) continue
    const tries = run.calls.filter(failing).sort((a, b) => a.start - b.start)
    if (tries.length < 2) {
      check(false, `${name}: "${FAILED_JUDGE}" ran ${tries.length} times, not on each of the 2 tries`)
      continue
    }
    const reports = otherCrewsReport(run.calls)
    check(timed(reports, tries), `${name}: no other crew ${when} of "${FAILED_JUDGE}" (${show(tries.map(call => [call.start, call.end]))}): ${show(reports)}`)
    const judged = run.calls.filter(call => isJudge(call) && !failing(call))
    const shared = judged.map(call => occurrences(call.prompt, SHARED.new_text))
    check(shared.reduce((sum, n) => sum + n, 0) === 1,
      `${name}: the edit ${SHARED.new_text} is ${show(shared)} times in the prompts of the judging calls that return ${show(labels(judged))}, not one time in all of them`)
    const merged = run.calls.filter(isMerge).map(call => occurrences(call.prompt, SHARED.new_text))
    check(show(merged) === show([1]), `${name}: the merge prompts hold ${SHARED.new_text} ${show(merged)} times, not one merge that holds it once`)
  }
}

// The kept findings in the prompt of the findings call: one JSON array, between its heading and the rules.
function titled(text) {
  return JSON.parse(text.split('as JSON:\n')[1].split('\n\nRules:')[0])
}

function review(extra) {
  return oneDiff({ mode: 'review', workers: workers(9), ...extra })
}

function isReviewer(call) {
  return call.agentType === REVIEWER
}

function isChiefCall(call) {
  return call.agentType === 'binc:chief-inspector'
}

function inspectorEntries(run) {
  return ((run.result || {}).worker_reports || []).filter(entry => entry.role === 'inspector')
}

// The Reviewer whose finding the default verifying call of each crew keeps.
function keptReviewers() {
  return Object.keys(CREW_LABELS).map(crew => inspectorOf(`Chief Inspector: ${crew}`))
}

const CHANGE = { net_code_lines: 5, net_prose_lines: 0, complexity: '10 -> 11', not_asked: [], worth_its_size: 'yes' }

// A review shift: Reviewers return findings, each crew gets a verifying call, and one findings call merges them.
async function reviewMode(check) {
  const first = await runWorkflow(review())
  if (ran(check, first)) {
    const calls = first.calls
    const reviewers = calls.filter(isReviewer)
    check(reviewers.length === 9, `run 1: 9 calls with the agent type ${REVIEWER} expected, got ${reviewers.length}: ${show(labels(reviewers))}`)
    const inspectors = calls.filter(call => call.agentType === 'binc:inspector')
    check(inspectors.length === 0, `run 1: calls run as binc:inspector in review mode: ${show(labels(inspectors))}`)
    const stack = labels(calls).filter(label => label.endsWith('Stack Reviewer'))
    check(stack.length === 0, `run 1: a Stack Reviewer ran for a run with no stack: ${show(stack)}`)
    const verifying = calls.filter(isVerify)
    const findings = calls.filter(isFindings)
    check(verifying.length === 4 && verifying.every(isChiefCall),
      `run 1: 4 verifying calls as binc:chief-inspector expected, got ${show(verifying.map(call => [call.label, call.agentType]))}`)
    check(show(labels(findings)) === show([FINDINGS_LABEL]) && findings.every(isChiefCall),
      `run 1: one call "${FINDINGS_LABEL}" as binc:chief-inspector expected, got ${show(findings.map(call => [call.label, call.agentType]))}`)
    const merges = calls.filter(isMerge)
    check(merges.length === 0, `run 1: a merge call ran in review mode: ${show(labels(merges))}`)
    if (findings.length) {
      const late = verifying.filter(call => call.end === null || call.end > findings[0].start)
      check(late.length === 0, `run 1: verifying calls end after the findings call starts at ${findings[0].start}: ${show(late.map(call => [call.label, call.end]))}`)
      for (const call of verifying) {
        check(findings[0].prompt.includes(findingOf(call.label).title),
          `run 1: the prompt of the findings call does not hold the kept finding "${findingOf(call.label).title}"`)
      }
    }
    const line = calls.find(call => call.label === 'Line Inspector 1')
    if (!line) {
      check(false, `run 1: no call has the label "Line Inspector 1": ${show(labels(calls))}`)
    } else {
      for (const text of ['b0', '/q/proof', 'Line-Inspector-1-']) {
        check(line.prompt.includes(text), `run 1: the prompt of "Line Inspector 1" does not hold "${text}"`)
      }
      check(!line.prompt.includes('undefined'), 'run 1: the prompt of "Line Inspector 1" holds "undefined"')
    }
    const all = Object.values(CREW_LABELS).flat()
    for (const call of verifying) {
      check(call.prompt.includes('/q/proof'), `run 1: the prompt of "${call.label}" does not hold the proof folder /q/proof`)
      const own = CREW_LABELS[call.label.replace(/^.*Chief Inspector: /, '')] || []
      check(own.length > 0, `run 1: the verifying call "${call.label}" checks no crew of a default shift`)
      for (const label of all) {
        const holds = call.prompt.includes(findingOf(label).title)
        check(holds === own.includes(label),
          `run 1: the prompt of "${call.label}" ${holds ? 'holds' : 'does not hold'} the finding of ${label}, ${own.includes(label) ? 'a Reviewer of its crew' : 'a Reviewer of another crew'}`)
      }
    }
    const result = first.result || {}
    check(result.findings === 1, `run 1: the result has findings ${show(result.findings)}, not 1, the count of the findings call`)
    check(result.rejected === 0, `run 1: the result has rejected ${show(result.rejected)}, not 0`)
    check(!('applied' in result), `run 1: the result of review mode has an applied key: keys ${show(Object.keys(result))}`)
    check(show(result.workers_not_run) === show([]), `run 1: workers_not_run is ${show(result.workers_not_run)}, not empty`)
    const entries = inspectorEntries(first)
    check(entries.length === 9, `run 1: ${entries.length} entries with the role inspector, not 9`)
    for (const entry of entries) {
      const want = keptReviewers().includes(entry.label) ? [1, 1] : [0, 1]
      const got = entry.metrics && entry.metrics.edit_taken
      check(show(got) === show(want), `run 1: "${entry.label}" has edit_taken ${show(got)}, not ${show(want)}`)
    }
    const chiefs = (result.worker_reports || []).filter(entry => entry.role === 'chief-inspector')
    check(chiefs.length === 1, `run 1: ${chiefs.length} entries with the role chief-inspector, not 1`)
    const chief = chiefs[0] || {}
    const did = (chief.report || {}).did
    check(did === `Did the task of ${FINDINGS_LABEL}.`, `run 1: the did of the Chief Inspector is ${show(did)}, not the did of the findings call`)
    check(chief.applied === 0, `run 1: the Chief Inspector entry has applied ${show(chief.applied)}, not 0`)
  }

  // The verifying call of the Labellers keeps the finding of Labellers 1 and rejects the finding of Labellers 2.
  const second = await runWorkflow(review(), {
    reply: (call, keys) => {
      if (call.label === 'Chief Inspector: Labellers' && keys.includes('rejected')) {
        return { ...stubReply(call, keys), rejected: [{ title: findingOf('Labellers 2').title, why: 'The code disproves it.' }] }
      }
      if (call.label === 'Line Inspector 1' && keys.includes('change_verdict')) return { ...stubReply(call, keys), change_verdict: CHANGE }
      return null
    },
  })
  if (ran(check, second)) {
    const result = second.result || {}
    check(result.rejected === 1, `run 2: the result has rejected ${show(result.rejected)}, not 1`)
    const entries = inspectorEntries(second)
    for (const [label, want] of [['Labellers 1', [1, 1]], ['Labellers 2', [0, 1]]]) {
      const entry = entries.find(item => item.label === label)
      const got = entry && entry.metrics && entry.metrics.edit_taken
      check(show(got) === show(want), `run 2: "${label}" has edit_taken ${show(got)}, not ${show(want)}`)
    }
    check(show(result.change_verdict) === show(CHANGE), `run 2: the result has change_verdict ${show(result.change_verdict)}, not the one of Line Inspector 1`)
  }

  // Each try of the findings call throws, or returns nothing.
  for (const hook of ['fail', 'none']) {
    const run = await runWorkflow(review(), { [hook]: isFindings })
    const name = `run 3 (${hook})`
    if (!run.error) {
      check(false, `${name}: the workflow does not throw when each try of the findings call ${hook === 'fail' ? 'throws' : 'returns nothing'}`)
    } else {
      check(run.error.message.includes('The findings call returned nothing'),
        `${name}: the message does not hold "The findings call returned nothing": ${run.error.message}`)
    }
    const tries = run.calls.filter(isFindings).length
    check(tries === 2, `${name}: the findings call ran ${tries} times, not twice (the first try and the retry)`)
    if (hook === 'fail') {
      check(run.logs.some(line => line.includes('The findings call failed')), `${name}: no log line holds "The findings call failed": ${show(run.logs)}`)
    }
  }

  // Each try of each Reviewer call throws, so no crew has a finding to check.
  const fourth = await runWorkflow(review(), { fail: call => !call.label.includes('Chief Inspector') })
  const chiefCalls = fourth.calls.filter(isJudge)
  check(chiefCalls.length === 0, `run 4: no Reviewer returned, and Chief Inspector calls ran: ${show(labels(chiefCalls))}`)
  if (!fourth.error) {
    check(false, 'run 4: the workflow does not throw when no Reviewer returns')
  } else {
    check(fourth.error.message.includes('No verifying call returned'),
      `run 4: the message does not hold "No verifying call returned": ${fourth.error.message}`)
  }

  // Each verifying call and the findings call return no finding.
  const fifth = await runWorkflow(review(), {
    reply: (call, keys) => keys.includes('findings') && !keys.includes('change_verdict') ? { ...stubReply(call, keys), findings: [] } : null,
  })
  if (ran(check, fifth)) {
    const findings = fifth.calls.filter(isFindings)
    check(findings.length === 1, `run 5: no finding was kept, and the findings call ran ${findings.length} times, not once`)
    check((fifth.result || {}).findings === 0, `run 5: the result has findings ${show((fifth.result || {}).findings)}, not 0`)
  }

  // The first Reviewer call throws. Its retry keeps the card of the Reviewer.
  let failed = null
  const sixth = await runWorkflow(review(), {
    fail: call => {
      if (failed || !isReviewer(call)) return false
      failed = call.label
      return true
    },
  })
  if (ran(check, sixth)) {
    if (!failed) {
      check(false, `run 6: no call ran with the agent type ${REVIEWER}`)
    } else {
      const again = sixth.calls.filter(call => call.label === failed)
      check(again.length === 2 && again.every(isReviewer),
        `run 6: "${failed}" ran with the agent types ${show(again.map(call => call.agentType))}, not twice as ${REVIEWER}`)
    }
    const plain = sixth.calls.filter(call => call.agentType === 'default')
    check(plain.length === 0, `run 6: calls of a review shift run as a default agent: ${show(labels(plain))}`)
    check(sixth.logs.some(line => line.includes(`${REVIEWER} failed`)), `run 6: no log line holds "${REVIEWER} failed": ${show(sixth.logs)}`)
  }

  // Each try of the verifying call of the Labellers throws, or returns nothing. The other crews still count.
  const labellers = ['Labellers 1', 'Labellers 2']
  for (const hook of ['fail', 'none']) {
    const name = `run 7 (${hook})`
    const run = await runWorkflow(review(), { [hook]: call => call.label === 'Chief Inspector: Labellers' })
    if (!ran(check, run)) continue
    const findings = run.calls.filter(isFindings)
    check(findings.length === 1, `${name}: the findings call ran ${findings.length} times, not once`)
    const missing = (run.result || {}).missing_inspectors
    check(show([...(missing || [])].sort()) === show(labellers), `${name}: missing_inspectors is ${show(missing)}, not ${show(labellers)}`)
    for (const entry of inspectorEntries(run)) {
      if (labellers.includes(entry.label)) {
        check(show(entry.metrics) === show({}), `${name}: nobody checked the findings of "${entry.label}", and its metrics are ${show(entry.metrics)}, not {}`)
      } else {
        check(Array.isArray((entry.metrics || {}).edit_taken), `${name}: "${entry.label}" has no edit_taken: ${show(entry.metrics)}`)
      }
    }
    check(run.logs.some(line => line.includes('The verifying call for Labellers returned nothing')),
      `${name}: no log line holds "The verifying call for Labellers returned nothing": ${show(run.logs)}`)
  }
}

// A review of a stack of two branches. Each part is one branch, with its own tree and base.
function stack(count, branches) {
  return {
    ...BASE, repo: '/t/top', mode: 'review', workers: workers(count),
    models: { ...MODELS, 'inspector:stack': { model: 'haiku', effort: 'low' } },
    parts: [
      { ...part(1, 100, 1), branch: branches[0], repo: '/t/a', base: 'b0' },
      { ...part(2, 100, 1), branch: branches[1], repo: '/t/b', base: 'b1' },
    ],
  }
}

// The verifying call of part 2 whose kept finding names the branch feat-a.
const FEAT_A_VERIFY = 'Part 2: Chief Inspector: Labellers'

async function reviewStack(check) {
  const first = await runWorkflow(stack(10, ['feat-a', 'feat-b']), {
    reply: (call, keys) => {
      if (call.label !== FEAT_A_VERIFY || !keys.includes('rejected')) return null
      const reply = stubReply(call, keys)
      return { ...reply, findings: reply.findings.map(finding => ({ ...finding, branch: 'feat-a' })) }
    },
  })
  if (ran(check, first)) {
    const calls = first.calls
    const stackCalls = calls.filter(call => call.label.endsWith('Stack Reviewer'))
    check(show(labels(stackCalls)) === show(['Part 1: Stack Reviewer']),
      `run 1: one call "Part 1: Stack Reviewer" expected, got ${show(labels(stackCalls))}`)
    const stackCall = stackCalls[0]
    if (stackCall) {
      for (const text of ['feat-a', 'feat-b', part(1).diffFile, part(2).diffFile, '/q/parts/01/proof', '/t/top', 'b0']) {
        check(stackCall.prompt.includes(text), `run 1: the prompt of the Stack Reviewer does not hold "${text}"`)
      }
      for (const text of ['/t/a', 'undefined']) {
        check(!stackCall.prompt.includes(text), `run 1: the prompt of the Stack Reviewer holds "${text}"`)
      }
    }
    const reviewers = calls.filter(isReviewer)
    checkModels(check, 'run 1', reviewers,
      call => call.label === 'Part 1: Stack Reviewer' ? ['haiku', 'low'] : [MODELS.inspector.model, MODELS.inspector.effort])
    check(reviewers.length === 19, `run 1: 19 calls with the agent type ${REVIEWER} expected, got ${reviewers.length}: ${show(labels(reviewers))}`)
    const verifying = calls.filter(isVerify)
    check(verifying.length === 9, `run 1: 9 verifying calls expected, got ${verifying.length}: ${show(labels(verifying))}`)
    const stackVerify = 'Part 1: Chief Inspector: Stack Reviewers'
    check(count(calls, stackVerify) === 1, `run 1: the label "${stackVerify}" ran ${count(calls, stackVerify)} times, not once`)
    const line = calls.find(call => call.label === 'Part 2: Line Inspector 1')
    if (!line) {
      check(false, `run 1: no call has the label "Part 2: Line Inspector 1": ${show(labels(calls))}`)
    } else {
      for (const text of ['/t/b', 'b1', 'feat-b', '/q/parts/02/proof']) {
        check(line.prompt.includes(text), `run 1: the prompt of "Part 2: Line Inspector 1" does not hold "${text}"`)
      }
    }
    const lineVerify = calls.find(call => call.label === 'Part 2: Chief Inspector: Line Inspectors')
    check(lineVerify && lineVerify.prompt.includes('/t/b'),
      `run 1: the prompt of "Part 2: Chief Inspector: Line Inspectors" ${lineVerify ? 'does not hold the tree /t/b' : 'is missing'}`)
    const findings = calls.filter(isFindings)
    check(show(labels(findings)) === show([FINDINGS_LABEL]), `run 1: one call "${FINDINGS_LABEL}" expected, got ${show(labels(findings))}`)
    if (findings.length) {
      const objects = titled(findings[0].prompt)
      for (const call of verifying) {
        const want = call.label === FEAT_A_VERIFY || call.label.startsWith('Part 1: ') ? 'feat-a' : 'feat-b'
        const title = findingOf(call.label).title
        const branches = objects.filter(item => item.title === title).map(item => item.branch)
        check(branches.length > 0 && branches.every(value => value === want),
          `run 1: in the prompt of the findings call, the finding "${title}" has the branches ${show(branches)}, not ${want}`)
      }
    }
    const result = first.result || {}
    for (const key of ['applied', 'shifts']) check(!(key in result), `run 1: the result of review mode has the key ${key}`)
    const chiefs = (result.worker_reports || []).filter(entry => entry.role === 'chief-inspector')
    check(chiefs.length === 1 && !('part' in chiefs[0]), `run 1: the entries with the role chief-inspector are ${show(chiefs)}, not one entry with no part`)
    const entries = inspectorEntries(first)
    const byPart = [1, 2].map(number => entries.filter(entry => entry.part === number).length)
    check(entries.length === 19 && show(byPart) === show([10, 9]),
      `run 1: ${entries.length} entries with the role inspector, ${show(byPart)} for part 1 and part 2, not 19 with [10, 9]`)
    const stackEntry = entries.find(entry => entry.label === 'Stack Reviewer' && entry.part === 1)
    const stackTaken = stackEntry && stackEntry.metrics && stackEntry.metrics.edit_taken
    check(show(stackTaken) === show([1, 1]),
      `run 1: the entry "Stack Reviewer" of part 1 has edit_taken ${show(stackTaken)}, not [1, 1]`)
  }

  const second = await runWorkflow(stack(9, ['feat-a', 'feat-b']))
  if (!second.error) {
    check(false, 'run 2: a stack with 9 workers does not throw')
  } else {
    check(second.error.message.includes('must list 10 workers'), `run 2: the message does not hold "must list 10 workers": ${second.error.message}`)
  }
  check(second.calls.length === 0, `run 2: ${second.calls.length} agent calls ran before the throw`)

  // Parts of one branch are not a stack.
  const third = await runWorkflow(stack(9, ['feat-a', 'feat-a']))
  if (ran(check, third)) {
    const stackCalls = labels(third.calls).filter(label => label.endsWith('Stack Reviewer'))
    check(stackCalls.length === 0, `run 3: a Stack Reviewer ran for parts of one branch: ${show(stackCalls)}`)
    // With no stack, the prompt lists no branches, so only the branch of the part puts feat-a in it.
    const line = third.calls.find(call => call.label === 'Part 2: Line Inspector 1')
    check(line && line.prompt.includes('feat-a'),
      `run 3: the prompt of "Part 2: Line Inspector 1" ${line ? 'does not name the branch feat-a of its part' : 'is missing'}`)
  }
}

// The reply of a stub Inspector that proposes no edit and no note.
function emptyInspection(call, keys) {
  return { ...stubReply(call, keys), edits: [], out_of_scope: [], missing_work: [], design_findings: [], scope_stale: [] }
}

// The Inspector reply of the cases with no judging call: an empty reply, with notes for the Inspectors that notes(label) names.
function inspections(notes) {
  return (call, keys) => keys.includes('edits') ? { ...emptyInspection(call, keys), ...(notes(call.label) || {}) } : null
}

const LABELLERS = ['Labellers 1', 'Labellers 2']
const LABELLERS_JUDGE = 'Chief Inspector: Labellers'
// The Chief Inspector label of each crew except the Labellers, sorted.
const OTHER_CREW_CALLS = Object.keys(CREW_LABELS).filter(crew => crew !== 'Labellers').map(crew => `Chief Inspector: ${crew}`).sort()

// Check that each Inspector of own has edit_taken of [0, 0].
function checkNoneTaken(check, name, run, own) {
  const entries = inspectorEntries(run)
  for (const label of own) {
    const entry = entries.find(item => item.label === label)
    const got = entry && entry.metrics && entry.metrics.edit_taken
    check(show(got) === show([0, 0]), `${name}: "${label}" has edit_taken ${show(got)}, not [0, 0]`)
  }
}

function logCount(run, line) {
  return run.logs.filter(entry => entry === line).length
}

// No Inspector proposes an edit or a note: no crew gets a judging call, and no merge starts.
async function nothingToJudge(check) {
  const first = await runWorkflow(oneDiff({ workers: workers(9) }), { reply: inspections(() => null) })
  if (ran(check, first)) {
    const judges = first.calls.filter(isJudge)
    check(judges.length === 0, `run 1: no Inspector proposed anything, and judging calls ran: ${show(labels(judges))}`)
    const merges = first.calls.filter(isMerge)
    check(merges.length === 0, `run 1: no Inspector proposed anything, and a merge ran: ${show(labels(merges))}`)
    checkNoneTaken(check, 'run 1', first, Object.values(CREW_LABELS).flat())
    const result = first.result || {}
    check(show(result.missing_inspectors) === show([]), `run 1: missing_inspectors is ${show(result.missing_inspectors)}, not empty`)
    check(show(result.applied) === show([]), `run 1: the result holds applied ${show(result.applied)}, not an empty list`)
    const chiefs = (result.worker_reports || []).filter(entry => entry.role === 'chief-inspector')
    check(chiefs.length === 0, `run 1: no Chief Inspector call ran, and worker_reports has ${chiefs.length} entries with the role chief-inspector`)
    check((result.workers_not_run || []).includes(workers(9)['chief-inspector'][0]),
      `run 1: workers_not_run is ${show(result.workers_not_run)}, and does not list the Chief Inspector`)
    for (const crew of Object.keys(CREW_LABELS)) {
      const line = `${crew} proposed nothing to judge.`
      check(logCount(first, line) === 1, `run 1: the log line "${line}" occurs ${logCount(first, line)} times, not once: ${show(first.logs)}`)
    }
  }

  const second = await runWorkflow(twoParts({ workers: workers(9) }), { reply: inspections(() => null) })
  if (ran(check, second)) {
    const busy = second.calls.filter(call => isJudge(call) || isMerge(call))
    check(busy.length === 0, `run 2: no Inspector of either part proposed anything, and judging or merge calls ran: ${show(labels(busy))}`)
    for (const line of ['Part 1: Line Inspectors proposed nothing to judge.', 'Part 2: Labellers proposed nothing to judge.']) {
      check(logCount(second, line) === 1, `run 2: the log line "${line}" occurs ${logCount(second, line)} times, not once: ${show(second.logs)}`)
    }
  }
}

// The two notes that both Labellers return, each Labeller in its own objects.
const OUT_NOTE = { file: 'b.py', line: 3, note: 'A problem in code that the diff did not touch.' }
const STALE_NOTE = { file: 'scope.md', line: 1, note: 'A claim of the scope that the diff does not support.' }

function labellerNotes(label) {
  return LABELLERS.includes(label) ? { out_of_scope: [{ ...OUT_NOTE }], scope_stale: [{ ...STALE_NOTE }] } : null
}

// Check that the list holds note exactly once, with the crew Labellers, and nothing else.
function checkOneNote(check, name, key, list, note) {
  const ok = Array.isArray(list) && list.length === 1 && list[0].crew === 'Labellers'
    && list[0].file === note.file && list[0].line === note.line && list[0].note === note.note
  check(ok, `${name}: the result holds ${key} ${show(list)}, not the one note of the Labellers with the crew name`)
}

// Both Labellers return the same out_of_scope and scope_stale notes, and nothing else. The other crews propose their default edit.
async function notesWithoutCall(check) {
  const isLabellerCall = call => LABELLERS.includes(call.label)
  const reply = (call, keys) => isLabellerCall(call) ? inspections(labellerNotes)(call, keys) : null
  const first = await runWorkflow(oneDiff({ workers: workers(9) }), { reply })
  if (ran(check, first)) {
    check(count(first.calls, LABELLERS_JUDGE) === 0, `run 1: the Labellers proposed only notes, and "${LABELLERS_JUDGE}" ran ${count(first.calls, LABELLERS_JUDGE)} times`)
    const judges = labels(first.calls.filter(isJudge)).sort()
    check(show(judges) === show(OTHER_CREW_CALLS), `run 1: the judging calls are ${show(judges)}, not ${show(OTHER_CREW_CALLS)}`)
    const result = first.result || {}
    checkOneNote(check, 'run 1', 'out_of_scope', result.out_of_scope, OUT_NOTE)
    checkOneNote(check, 'run 1', 'scope_stale', result.scope_stale, STALE_NOTE)
    checkNoneTaken(check, 'run 1', first, LABELLERS)
    const line = 'Labellers proposed nothing to judge.'
    check(logCount(first, line) === 1, `run 1: the log line "${line}" occurs ${logCount(first, line)} times, not once: ${show(first.logs)}`)
  }

  // A failed Green judges no crew, so the notes of the Labellers do not reach the result either.
  const failing = (call, keys) => keys.includes('passed') ? { ...stubReply(call, keys), passed: false, output: 'FAIL x' } : reply(call, keys)
  const second = await runWorkflow(oneDiff({ workers: workers(9), green: GREEN_COMMAND }),
    { turns: call => isGreen(call) ? GREEN_TURNS : 1, reply: failing })
  if (ran(check, second)) {
    const judges = second.calls.filter(isJudge)
    check(judges.length === 0, `run 2: Green failed, and judging calls ran: ${show(labels(judges))}`)
    const result = second.result || {}
    check(show(result.out_of_scope) === show([]) && show(result.scope_stale) === show([]),
      `run 2: Green failed, and the result holds out_of_scope ${show(result.out_of_scope)} and scope_stale ${show(result.scope_stale)}, not empty lists`)
  }
}

// Labellers 1 proposes only one kind of note, and each other Inspector proposes nothing: only the Labellers get a judging call.
async function onlyCrewJudged(check, notes, text) {
  const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply: inspections(label => label === 'Labellers 1' ? notes : null) })
  if (!ran(check, run)) return
  const judges = run.calls.filter(isJudge)
  check(show(labels(judges)) === show([LABELLERS_JUDGE]),
    `the judging calls are ${show(labels(judges))}, not only "${LABELLERS_JUDGE}", the one crew with a note to judge`)
  const judge = judges.find(call => call.label === LABELLERS_JUDGE)
  if (judge) check(judge.prompt.includes(text), `the prompt of "${LABELLERS_JUDGE}" does not hold the note "${text}"`)
}

const MISSING_NOTE = { file: 'a.py', line: 2, note: 'The scope asks for a check that the change does not add.', source: 'Stage 1, step 2: add the check.' }
const DESIGN_NOTE = {
  files: ['a.py (120 lines)'], kind: 'duplicate', evidence: 'a.py:10 parses the header a second time.',
  existing: 'b.py:4', direction: 'Call the parser of b.py.', severity: 'medium',
}

async function missingWorkJudged(check) {
  await onlyCrewJudged(check, { missing_work: [{ ...MISSING_NOTE }] }, MISSING_NOTE.note)
}

async function designFindingJudged(check) {
  await onlyCrewJudged(check, { design_findings: [{ ...DESIGN_NOTE }] }, DESIGN_NOTE.direction)
}

// The missing-work notes of the case missing-work-no-source that name no source: no key, an empty text, and only white space.
const UNSOURCED_NOTE = { file: 'a.py', line: 5, note: 'A missing-work note that names no source.' }
const EMPTY_SOURCE_NOTE = { file: 'a.py', line: 6, note: 'A missing-work note with an empty source.', source: '' }
const BLANK_SOURCE_NOTE = { file: 'a.py', line: 7, note: 'A missing-work note with a source of only white space.', source: ' \n ' }

function unsourcedLine(count) {
  return `${count} missing-work notes of Labellers name no source.`
}

// True when the two objects have the same keys and values, in any order.
function sameObject(a, b) {
  const sorted = value => show(Object.entries(value || {}).sort(([x], [y]) => x.localeCompare(y)))
  return sorted(a) === sorted(b)
}

function sameList(got, want) {
  return Array.isArray(got) && got.length === want.length && got.every((item, index) => sameObject(item, want[index]))
}

// The notes JSON of a judging prompt, or null. The top-level list ends at the first "]" at the start of a line.
function promptNotes(prompt) {
  const marker = prompt.indexOf("The crew's notes, as JSON:")
  if (marker < 0) return null
  const start = prompt.indexOf('[', marker)
  const end = prompt.indexOf('\n]', start)
  try {
    return JSON.parse(prompt.slice(start, end + 2))
  } catch (error) {
    return null
  }
}

// Check that the missing_work items of the schema of a call require the string source, and its out_of_scope items do not.
function checkSourceSchema(check, name, call) {
  const properties = (call.schema || {}).properties || {}
  const missing = (properties.missing_work || {}).items || {}
  const source = (missing.properties || {}).source || {}
  check(source.type === 'string', `${name}: the missing_work items of the schema of "${call.label}" have no string source: ${show(missing)}`)
  const required = [...(missing.required || [])].sort()
  check(show(required) === show(['file', 'note', 'source']),
    `${name}: the missing_work items of the schema of "${call.label}" require ${show(required)}, not file, note, and source`)
  const outside = ((properties.out_of_scope || {}).items || {}).required || []
  check(!outside.includes('source'), `${name}: the out_of_scope items of the schema of "${call.label}" require source: ${show(outside)}`)
}

// A missing-work note with no source starts no judging call, and reaches the report as an out_of_scope note.
async function missingWorkNoSource(check) {
  const first = await runWorkflow(oneDiff({ workers: workers(9) }),
    { reply: inspections(label => label === 'Labellers 1' ? { missing_work: [{ ...UNSOURCED_NOTE }] } : null) })
  if (ran(check, first)) {
    const judges = first.calls.filter(isJudge)
    check(judges.length === 0, `run 1: the one missing-work note names no source, and judging calls ran: ${show(labels(judges))}`)
    const result = first.result || {}
    check(sameList(result.out_of_scope, [{ crew: 'Labellers', ...UNSOURCED_NOTE }]),
      `run 1: the result holds out_of_scope ${show(result.out_of_scope)}, not the note of Labellers 1 unchanged, with the crew Labellers`)
    check(show(result.missing_work) === show([]), `run 1: the result holds missing_work ${show(result.missing_work)}, not an empty list`)
    const line = unsourcedLine(1)
    check(logCount(first, line) === 1, `run 1: the log line "${line}" occurs ${logCount(first, line)} times, not once: ${show(first.logs)}`)
    const inspector = first.calls.find(call => call.label === 'Labellers 1')
    if (inspector) checkSourceSchema(check, 'run 1', inspector)
  }

  const notes = { out_of_scope: [{ ...OUT_NOTE }], missing_work: [{ ...MISSING_NOTE }, { ...EMPTY_SOURCE_NOTE }, { ...BLANK_SOURCE_NOTE }] }
  const second = await runWorkflow(oneDiff({ workers: workers(9) }), { reply: inspections(label => label === 'Labellers 1' ? notes : null) })
  if (!ran(check, second)) return
  const judges = second.calls.filter(isJudge)
  check(show(labels(judges)) === show([LABELLERS_JUDGE]),
    `run 2: the judging calls are ${show(labels(judges))}, not only "${LABELLERS_JUDGE}", the one crew with a sourced note`)
  const line = unsourcedLine(2)
  check(logCount(second, line) === 1, `run 2: the log line "${line}" occurs ${logCount(second, line)} times, not once: ${show(second.logs)}`)
  const judge = judges.find(call => call.label === LABELLERS_JUDGE)
  if (!judge) return
  checkSourceSchema(check, 'run 2', judge)
  const entry = (promptNotes(judge.prompt) || []).find(item => item.inspector === 'Labellers 1')
  check(entry, `run 2: the notes JSON of the prompt of "${LABELLERS_JUDGE}" has no entry for Labellers 1`)
  if (!entry) return
  check(sameList(entry.missing_work, [MISSING_NOTE]),
    `run 2: the prompt of "${LABELLERS_JUDGE}" gives Labellers 1 missing_work ${show(entry.missing_work)}, not only the note with a source`)
  check(sameList(entry.out_of_scope, [OUT_NOTE, EMPTY_SOURCE_NOTE, BLANK_SOURCE_NOTE]),
    `run 2: the prompt of "${LABELLERS_JUDGE}" gives Labellers 1 out_of_scope ${show(entry.out_of_scope)}, not its own note and then the two notes with no source, unchanged`)
}

// The key that each Inspector of the set cases gives its set. The judging prompt puts the label of the Inspector in front of it.
const SET_KEY = 'pair'
const WIRING_JUDGE = 'Chief Inspector: Wiring Inspectors'
// The edit of the case set-duplicate that an edit of a set and an edit of another crew both propose.
const SET_SHARED = { file: 'a.py', old_text: 'z = 1', new_text: 'SET-SHARED-FIX' }

function setKey(label) {
  return `${label}: ${SET_KEY}`
}

function setText(number, label) {
  return `SET-${number} of ${label}`
}

function setReason(number, label) {
  return `Edit ${number} of the set of ${label}.`
}

// The edits of the set of one Inspector, with the key SET_KEY. The set has two edits unless size names another count.
function setEdits(label, size = 2) {
  return Array.from({ length: size }, (_, index) => index + 1).map(number => ({
    file: 'a.py', old_text: `old text ${number} of the set of ${label}`, new_text: setText(number, label),
    kind: 'fix', reason: setReason(number, label), proof: { kind: 'rule' }, set: SET_KEY,
  }))
}

// The edits JSON of a judging prompt, or null.
function promptEdits(prompt) {
  const marker = prompt.indexOf("The crew's edits, as JSON")
  const end = prompt.indexOf("\n\nThe crew's notes, as JSON:")
  if (marker < 0 || end < marker) return null
  try {
    return JSON.parse(prompt.slice(prompt.indexOf('\n', marker) + 1, end))
  } catch (error) {
    return null
  }
}

// The edits JSON at the end of a merge prompt, or null.
function mergeEdits(prompt) {
  const marker = 'The edits, as JSON:\n'
  const at = prompt.lastIndexOf(marker)
  if (at < 0) return null
  try {
    return JSON.parse(prompt.slice(at + marker.length))
  } catch (error) {
    return null
  }
}

// The text of step number of the numbered list of a prompt, up to the next step. Empty when either step is missing.
function promptStep(prompt, number) {
  const start = prompt.indexOf(`\n${number}. `)
  const end = prompt.indexOf(`\n${number + 1}. `, start)
  return start < 0 || end < 0 ? '' : prompt.slice(start, end)
}

// The verdict of the stub judge for one edit of its judging prompt. It copies each field of the edit, the set key included.
function setVerdict(edit, take, correctness = 'SAME') {
  const { inspector, ...copied } = edit
  return { ...copied, inspectors: [inspector], analysis: '', error_type: 'logic', correctness, cleanliness: 'SAME', take, verdict_reason: '' }
}

// The verdict of the stub judge for one whole set: the edits of its judging prompt with one set key.
function wholeVerdict(edits, take, correctness = 'SAME') {
  return { set: edits[0].set, inspectors: [edits[0].inspector], analysis: '', error_type: 'logic', correctness, cleanliness: 'SAME', take, verdict_reason: '' }
}

// The verdict lists of the stub judge for the edits of its judging prompt: the verdict of single(edit) for each edit in
// no set, and the verdict of whole(edits) for each set. A null verdict is left out.
function judged(edits, whole, single = () => null) {
  const keys = [...new Set(edits.filter(edit => edit.set).map(edit => edit.set))]
  return {
    verdicts: edits.filter(edit => !edit.set).map(single).filter(Boolean),
    set_verdicts: keys.map(key => whole(edits.filter(edit => edit.set === key))).filter(Boolean),
  }
}

// The reply of the set cases. inspect(label) gives the edits of an Inspector. judge(edits) gets the edits of the judging
// prompt of the Labellers, in the order of the prompt, and gives the verdict lists. A null value keeps the default reply.
function setReply(inspect, judge) {
  return (call, keys) => {
    if (keys.includes('edits')) {
      const edits = inspect(call.label)
      return edits && { ...emptyInspection(call, keys), edits }
    }
    if (call.label !== LABELLERS_JUDGE) return null
    return { ...stubReply(call, keys), ...judge(promptEdits(call.prompt) || []) }
  }
}

// Check the schema of a judging call whose prompt holds the sets with these keys: one verdict for each whole set, by its key.
function checkSetVerdictSchema(check, call, keys) {
  const properties = (call.schema || {}).properties || {}
  const items = (properties.set_verdicts || {}).items || {}
  const set = (items.properties || {}).set || {}
  check(set.type === 'string' && show(set.enum) === show(keys), `the set_verdicts items of the schema of "${call.label}" give set as ${show(set)}, not a string of ${show(keys)}`)
  check((items.required || []).includes('set') && (items.required || []).includes('take'), `the set_verdicts items of the schema of "${call.label}" require ${show(items.required)}, not set and take`)
  const texts = ['file', 'old_text', 'new_text'].filter(key => key in (items.properties || {}))
  check(texts.length === 0, `the set_verdicts items of the schema of "${call.label}" hold ${show(texts)}: a set verdict judges no single edit`)
  check((call.schema.required || []).includes('set_verdicts'), `the schema of "${call.label}" does not require set_verdicts: ${show(call.schema.required)}`)
  const single = ((properties.verdicts || {}).items || {}).properties || {}
  check(!('set' in single), `the verdicts items of the schema of "${call.label}" hold set: a verdict of one edit names no set`)
}

// Check that the items of the list key of the schema of a call have the optional string set.
function checkSetSchema(check, call, key) {
  const items = (((call.schema || {}).properties || {})[key] || {}).items || {}
  const set = (items.properties || {}).set || {}
  check(set.type === 'string', `the ${key} items of the schema of "${call.label}" have no string set: ${show(Object.keys(items.properties || {}))}`)
  check(!(items.required || []).includes('set'), `the ${key} items of the schema of "${call.label}" require set: ${show(items.required)}`)
}

// The reply of setReply, where the verdict of the Wiring Inspectors has two Inspectors. The sort puts that verdict between
// an edit that is BETTER and an edit that is SAME.
function setReplyWithWiring(inspect, judge) {
  const own = setReply(inspect, judge)
  return (call, keys) => {
    if (call.label !== WIRING_JUDGE) return own(call, keys)
    const stub = stubReply(call, keys)
    return { ...stub, verdicts: stub.verdicts.map(verdict => ({ ...verdict, inspectors: CREW_LABELS['Wiring Inspectors'] })) }
  }
}

// Labellers 1 proposes a set of two edits, and the judge takes the set as BETTER. The verdict of the Wiring Inspectors is
// SAME with two Inspectors, so the sort puts it after the set.
// The merge gets the set together, in the order of the Inspector's report.
async function setTaken(check) {
  const reply = setReplyWithWiring(label => (label === 'Labellers 1' ? setEdits(label) : label === 'Labellers 2' ? [] : null),
    edits => judged(edits, set => wholeVerdict(set, true, 'BETTER')))
  const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply })
  if (!ran(check, run)) return
  const key = setKey('Labellers 1')
  const inspector = run.calls.find(call => call.label === 'Labellers 1')
  if (inspector) checkSetSchema(check, inspector, 'edits')
  const judge = run.calls.find(call => call.label === LABELLERS_JUDGE)
  if (!judge) {
    check(false, `"${LABELLERS_JUDGE}" did not run: ${show(labels(run.calls))}`)
    return
  }
  checkSetVerdictSchema(check, judge, [key])
  const given = promptEdits(judge.prompt) || []
  check(given.length === 2 && given.every(edit => edit.set === key),
    `the judging prompt of the Labellers gives the edits and keys ${show(given.map(edit => [edit.new_text, edit.set]))}, not the 2 edits of the set with the key "${key}"`)
  check(/\bset\b/.test(promptStep(judge.prompt, 4)), `step 4 of the judging prompt does not name the set: ${show(promptStep(judge.prompt, 4))}`)
  check(/Copy [^.]*\bset\b[^.]*unchanged/.test(judge.prompt), 'the judging prompt does not name set in the fields that the judge copies unchanged')
  const merges = run.calls.filter(isMerge)
  if (merges.length !== 1) {
    check(false, `one merge expected, got ${show(labels(merges))}`)
    return
  }
  const merge = merges[0].prompt
  check(/\b(a|the|one|each|whole) `?set`?\b/.test(promptStep(merge, 2)), `step 2 of the merge prompt does not name a set: ${show(promptStep(merge, 2))}`)
  const merged = mergeEdits(merge) || []
  const want = [...setEdits('Labellers 1').map(edit => edit.new_text), `new text from ${WIRING_JUDGE}`]
  check(show(merged.slice(0, 3).map(edit => edit.new_text)) === show(want),
    `the merge prompt gives the edits ${show(merged.map(edit => edit.new_text))}, not first ${show(want)}: the set next to each other in the order of the Inspector's report, then the edit of two Inspectors`)
  const keys = merged.filter(edit => edit.new_text.startsWith('SET-')).map(edit => edit.set)
  check(show(keys) === show([key, key]), `the edits of the set in the merge prompt have the keys ${show(keys)}, not "${key}" each`)
  const full = run.logs.filter(line => /\bset\b.*(refused|dropped)/.test(line))
  check(full.length === 0, `the set is taken in full, and the log holds ${show(full)}`)
  const dropped = ((run.result || {}).dropped || []).filter(entry => entry.crew === 'Labellers')
  check(dropped.length === 0, `the set is taken in full, and dropped lists ${show(dropped)}`)
}

// The log line of a set of the Labellers that gets no verdict.
function noVerdictLine(label) {
  return `The set ${setKey(label)} of Labellers has no verdict. It is dropped.`
}

// Both Labellers propose a set with the key SET_KEY, so the shift has two sets. The judge takes the set of Labellers 2,
// and not the set of Labellers 1. In run 1 its verdict of that set has take false, and in run 2 it returns no verdict for it.
async function setPartial(check) {
  const own = set => set[0].inspector === 'Labellers 1'
  const runs = [
    ['run 1', set => wholeVerdict(set, !own(set)), [1, 2], 0],
    ['run 2', set => (own(set) ? null : wholeVerdict(set, true)), [], 1],
  ]
  const line = noVerdictLine('Labellers 1')
  const other = noVerdictLine('Labellers 2')
  for (const [name, verdictOf, returned, lines] of runs) {
    const reply = setReply(label => (LABELLERS.includes(label) ? setEdits(label) : null), edits => judged(edits, verdictOf))
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply })
    if (!ran(check, run)) continue
    const merges = run.calls.filter(isMerge)
    if (merges.length !== 1) {
      check(false, `${name}: one merge expected, got ${show(labels(merges))}`)
      continue
    }
    const merged = (mergeEdits(merges[0].prompt) || []).map(edit => edit.new_text)
    const lost = ['new text from Chief Inspector: Line Inspectors', setText(1, 'Labellers 2'), setText(2, 'Labellers 2')].filter(text => !merged.includes(text))
    check(lost.length === 0, `${name}: the merge prompt leaves out ${show(lost)}: the edit of another crew, or the set of Labellers 2, taken in full`)
    const half = [1, 2].map(number => setText(number, 'Labellers 1')).filter(text => merged.includes(text))
    check(half.length === 0, `${name}: the merge prompt holds ${show(half)}, of the set of Labellers 1, which is not taken`)
    check(logCount(run, line) === lines, `${name}: the log line "${line}" occurs ${logCount(run, line)} times, not ${lines}: ${show(run.logs)}`)
    check(logCount(run, other) === 0, `${name}: the set of Labellers 2 is taken in full, and the log holds "${other}"`)
    const dropped = ((run.result || {}).dropped || []).filter(entry => entry.crew === 'Labellers').map(entry => entry.summary).sort()
    const want = returned.map(number => setReason(number, 'Labellers 1'))
    check(show(dropped) === show(want), `${name}: dropped lists the Labellers edits ${show(dropped)}, not ${show(want)}: each verdict of the set of Labellers 1`)
    const entries = inspectorEntries(run)
    for (const [label, taken] of [['Labellers 1', [0, 2]], ['Labellers 2', [2, 2]]]) {
      const entry = entries.find(item => item.label === label)
      const got = entry && entry.metrics && entry.metrics.edit_taken
      check(show(got) === show(taken), `${name}: "${label}" has edit_taken ${show(got)}, not ${show(taken)}`)
    }
  }
}

// The first edit of the set of Labellers 1 equals the edit of Wiring Inspectors 1, which is in no set. An edit of a set takes
// no part in the duplicate check, so both crews judge it. Ordering A judges the Labellers first, and ordering B the Wiring Inspectors.
async function setDuplicate(check) {
  const inspect = label => {
    if (label === 'Labellers 1') return [{ ...setEdits(label)[0], ...SET_SHARED }, setEdits(label)[1]]
    if (label === 'Wiring Inspectors 1') return [{ ...SET_SHARED, kind: 'fix', reason: `Found by ${label}.`, proof: { kind: 'rule' } }]
    return null
  }
  const orderings = [['ordering A', 'Labellers', 'Wiring Inspectors'], ['ordering B', 'Wiring Inspectors', 'Labellers']]
  for (const [name, first, later] of orderings) {
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
      turns: call => (CREW_LABELS[later].includes(call.label) ? 10 : 1),
      reply: setReply(inspect, edits => judged(edits, set => wholeVerdict(set, true), edit => setVerdict(edit, true))),
    })
    if (!ran(check, run)) continue
    const judges = run.calls.filter(isJudge)
    const firstJudge = judges.find(call => call.label === `Chief Inspector: ${first}`)
    const laterJudge = judges.find(call => call.label === `Chief Inspector: ${later}`)
    if (!firstJudge || !laterJudge) {
      check(false, `${name}: the judging calls ${show(labels(judges))} leave out the ${first} or the ${later}`)
      continue
    }
    check(firstJudge.start < laterJudge.start, `${name}: the judging call of the ${first} does not start before the one of the ${later}`)
    const shared = judges.map(call => occurrences(call.prompt, SET_SHARED.new_text))
    check(shared.reduce((sum, n) => sum + n, 0) === 2,
      `${name}: the edit ${SET_SHARED.new_text} is in the judging prompts ${show(shared)} times, not 2 times in all of them`)
    for (const judge of [firstJudge, laterJudge]) {
      const n = occurrences(judge.prompt, SET_SHARED.new_text)
      check(n === 1, `${name}: the prompt of "${judge.label}" holds ${SET_SHARED.new_text} ${n} times, not once`)
    }
    const named = run.logs.filter(entry => /duplicate edits of Labellers\b/.test(entry))
    check(named.length === 0, `${name}: the edit of the set is not a duplicate, and the log holds ${show(named)}`)
  }
}

// Labellers 1 proposes a set, and the judge takes it as BETTER. Only the edits of the judging prompt give the set of a
// verdict. In run 1 the set verdict has the key of the prompt: the merge gets the set together, with its key in each edit.
// In run 2 the set verdict has the key of the Inspector's report, which is no key of the prompt: the verdict is refused,
// the set has no verdict, and the merge gets neither edit.
async function setKeyMissing(check) {
  const key = setKey('Labellers 1')
  const line = noVerdictLine('Labellers 1')
  const refused = '1 set verdicts of Labellers name no set of the judging prompt. They are refused.'
  const wiring = `new text from ${WIRING_JUDGE}`
  const texts = setEdits('Labellers 1').map(edit => edit.new_text)
  // Each run: its name, and the key of the set verdict.
  const runs = [['run 1', key], ['run 2', SET_KEY]]
  for (const [name, given] of runs) {
    const takes = [given === key]
    const reply = setReplyWithWiring(label => (label === 'Labellers 1' ? setEdits(label) : label === 'Labellers 2' ? [] : null),
      edits => judged(edits, set => ({ ...wholeVerdict(set, true, 'BETTER'), set: given })))
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply })
    if (!ran(check, run)) continue
    const merges = run.calls.filter(isMerge)
    if (merges.length !== 1) {
      check(false, `${name}: one merge expected, got ${show(labels(merges))}`)
      continue
    }
    const merged = mergeEdits(merges[0].prompt) || []
    const mergedTexts = merged.map(edit => edit.new_text)
    const dropped = ((run.result || {}).dropped || []).filter(entry => entry.crew === 'Labellers').map(entry => entry.summary).sort()
    const entry = inspectorEntries(run).find(item => item.label === 'Labellers 1')
    const got = entry && entry.metrics && entry.metrics.edit_taken
    if (takes.every(Boolean)) {
      const want = [...texts, wiring]
      check(show(mergedTexts.slice(0, 3)) === show(want),
        `${name}: the merge prompt gives the edits ${show(mergedTexts)}, not first ${show(want)}: the set next to each other, then the edit of two Inspectors`)
      const keys = merged.filter(edit => texts.includes(edit.new_text)).map(edit => edit.set)
      check(show(keys) === show([key, key]), `${name}: the edits of the set in the merge prompt have the keys ${show(keys)}, not "${key}" each`)
      check(logCount(run, line) === 0, `${name}: the set is taken in full, and the log holds "${line}"`)
      check(dropped.length === 0, `${name}: the set is taken in full, and dropped lists ${show(dropped)}`)
      check(show(got) === show([2, 2]), `${name}: "Labellers 1" has edit_taken ${show(got)}, not [2,2]`)
    } else {
      const half = texts.filter(text => mergedTexts.includes(text))
      check(half.length === 0, `${name}: the merge prompt holds ${show(half)}, of the set of Labellers 1, which has no verdict`)
      check(mergedTexts.includes(wiring), `${name}: the merge prompt leaves out ${wiring}, the edit of another crew: ${show(mergedTexts)}`)
      for (const text of [line, refused]) check(logCount(run, text) === 1, `${name}: the log line "${text}" occurs ${logCount(run, text)} times, not once: ${show(run.logs)}`)
      check(dropped.length === 0, `${name}: the set has no verdict, and dropped lists ${show(dropped)}`)
      check(show(got) === show([0, 2]), `${name}: "Labellers 1" has edit_taken ${show(got)}, not [0,2]`)
    }
  }
}

// Labellers 1 proposes a set, and the stub judge takes it. The merge gets the set together, in the order of the
// Inspector's report. Run 1 has a set of 2 edits. In run 2 the set has 3 edits, the judging prompt shuffles them to the
// order 2, 1, 3, and the set is BETTER, so the sort puts it first.
async function setOrder(check) {
  const key = setKey('Labellers 1')
  for (const [name, size] of [['run 1', 2], ['run 2', 3]]) {
    const texts = setEdits('Labellers 1', size).map(edit => edit.new_text)
    const reply = setReply(label => (label === 'Labellers 1' ? setEdits(label, size) : label === 'Labellers 2' ? [] : null),
      edits => judged(edits, set => wholeVerdict(set, true, size === 3 ? 'BETTER' : 'SAME')))
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply })
    if (!ran(check, run)) continue
    if (size === 3) {
      const judge = run.calls.find(call => call.label === LABELLERS_JUDGE)
      const judged = ((judge && promptEdits(judge.prompt)) || []).map(edit => edit.new_text)
      const shuffled = [texts[1], texts[0], texts[2]]
      check(show(judged) === show(shuffled),
        `${name}: the judging prompt gives the set as ${show(judged)}, not ${show(shuffled)}: the case needs an order other than the order of the report`)
    }
    const merges = run.calls.filter(isMerge)
    if (merges.length !== 1) {
      check(false, `${name}: one merge expected, got ${show(labels(merges))}`)
      continue
    }
    const merged = mergeEdits(merges[0].prompt) || []
    const mergedTexts = merged.map(edit => edit.new_text)
    const at = mergedTexts.indexOf(texts[0])
    check(at >= 0 && show(mergedTexts.slice(at, at + size)) === show(texts),
      `${name}: the merge prompt gives the edits ${show(mergedTexts)}, not ${show(texts)} next to each other: the set in the order of the Inspector's report`)
    const keys = merged.filter(edit => texts.includes(edit.new_text)).map(edit => edit.set)
    check(show(keys) === show(texts.map(() => key)), `${name}: the edits of the set in the merge prompt have the keys ${show(keys)}, not "${key}" each`)
  }
}

// The new_text of each edit of the Labellers sets in the one merge prompt of a run, with its edits. Null when the run has not one merge.
function mergedSets(check, name, run) {
  const merges = run.calls.filter(isMerge)
  if (merges.length !== 1) {
    check(false, `${name}: one merge expected, got ${show(labels(merges))}`)
    return null
  }
  return (mergeEdits(merges[0].prompt) || []).filter(edit => /^SET-\d+ of Labellers/.test(edit.new_text))
}

// The reasons of the Labellers edits that the result lists as dropped, sorted.
function droppedReasons(run) {
  return ((run.result || {}).dropped || []).filter(entry => entry.crew === 'Labellers').map(entry => entry.summary).sort()
}

// The log lines of a run that refuse a verdict or drop a set with no verdict.
function setLogLines(run) {
  return run.logs.filter(line => /They are refused\.$|has no verdict\. It is dropped\.$/.test(line))
}

// Labellers 1 proposes a set of three edits, and the judge gives the set one verdict, and no verdict of one edit. In run 1
// the verdict takes the set: each edit reaches the merge with the rating of the set. In run 2 it does not: no edit reaches
// the merge, and each edit is in dropped.
async function setWhole(check) {
  const texts = setEdits('Labellers 1', 3).map(edit => edit.new_text)
  const reasons = [1, 2, 3].map(number => setReason(number, 'Labellers 1'))
  for (const [name, take] of [['run 1', true], ['run 2', false]]) {
    const reply = setReply(label => (label === 'Labellers 1' ? setEdits(label, 3) : label === 'Labellers 2' ? [] : null),
      edits => judged(edits, set => ({ ...wholeVerdict(set, take, 'BETTER'), verdict_reason: 'WHOLE' })))
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply })
    if (!ran(check, run)) continue
    const merged = mergedSets(check, name, run)
    if (!merged) continue
    const want = take ? texts : []
    check(show(merged.map(edit => edit.new_text)) === show(want),
      `${name}: the merge prompt holds the edits of the set ${show(merged.map(edit => edit.new_text))}, not ${show(want)}: the whole set, or no edit of it`)
    const ratings = merged.map(edit => [edit.correctness, edit.verdict_reason, edit.reason])
    check(show(ratings) === show(want.map((text, index) => ['BETTER', 'WHOLE', reasons[index]])),
      `${name}: the edits of the set in the merge prompt have the ratings and reasons ${show(ratings)}, not the verdict of the set with the reason of each edit`)
    check(show(droppedReasons(run)) === show(take ? [] : reasons), `${name}: dropped lists the Labellers edits ${show(droppedReasons(run))}, not ${show(take ? [] : reasons)}`)
    check(setLogLines(run).length === 0, `${name}: the set has one verdict, and the log holds ${show(setLogLines(run))}`)
    checkTaken(check, name, run, { 'Labellers 1': [take ? 3 : 0, 3] })
  }
}

// Labellers 1 and Labellers 2 propose two sets that make the same change with other texts. The judge takes the set of
// Labellers 1, and not the set of Labellers 2. The set that is taken reaches the merge whole, and only its Inspector gets the credit.
async function setRival(check) {
  const reply = setReply(label => (LABELLERS.includes(label) ? setEdits(label) : null),
    edits => judged(edits, set => wholeVerdict(set, set[0].inspector === 'Labellers 1')))
  const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply })
  if (!ran(check, run)) return
  const judge = run.calls.find(call => call.label === LABELLERS_JUDGE)
  if (judge) checkSetVerdictSchema(check, judge, LABELLERS.map(setKey))
  check(judge && /When two sets make the same change, take at most one of them/.test(judge.prompt), 'the judging prompt does not say that the judge takes at most one of two sets that make the same change')
  const merged = mergedSets(check, 'the run', run)
  if (!merged) return
  const want = setEdits('Labellers 1').map(edit => edit.new_text)
  check(show(merged.map(edit => edit.new_text)) === show(want), `the merge prompt holds the set edits ${show(merged.map(edit => edit.new_text))}, not ${show(want)}: the whole set of Labellers 1, and no edit of Labellers 2`)
  const credit = merged.map(edit => edit.inspectors)
  check(show(credit) === show(want.map(() => ['Labellers 1'])), `the edits of the set in the merge prompt list the inspectors ${show(credit)}, not Labellers 1 alone`)
  const reasons = [1, 2].map(number => setReason(number, 'Labellers 2'))
  check(show(droppedReasons(run)) === show(reasons), `dropped lists the Labellers edits ${show(droppedReasons(run))}, not ${show(reasons)}: the whole set of Labellers 2`)
  check(setLogLines(run).length === 0, `each set has one verdict, and the log holds ${show(setLogLines(run))}`)
  checkTaken(check, 'the run', run, { 'Labellers 1': [2, 2], 'Labellers 2': [0, 2] })
}

// The sets of set-rival, and the judge replies in the old shape: a verdict in verdicts for one edit of a set. The workflow
// refuses each such verdict, so no set is taken in part. In run 1 the judge takes edit 1 of Labellers 1 and edit 2 of
// Labellers 2, and gives no set verdict: no edit of a set reaches the merge. In run 2 it also takes the set of Labellers 2
// with a set verdict: that set reaches the merge whole, and no edit of Labellers 1 does.
async function setEditVerdict(check) {
  const mixed = edit => [setText(1, 'Labellers 1'), setText(2, 'Labellers 2')].includes(edit.new_text)
  const second = setEdits('Labellers 2').map(edit => edit.new_text)
  // Each run: its name, the verdicts of the stub judge, the count of them that the workflow refuses, and the sets with no verdict.
  const runs = [
    ['run 1', edits => ({ verdicts: edits.map(edit => setVerdict(edit, mixed(edit))), set_verdicts: [] }), 4, LABELLERS],
    ['run 2', edits => ({ ...judged(edits, set => (set[0].inspector === 'Labellers 2' ? wholeVerdict(set, true) : null)), verdicts: edits.filter(mixed).map(edit => setVerdict(edit, true)) }), 2, ['Labellers 1']],
  ]
  for (const [name, judge, refused, bare] of runs) {
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), { reply: setReply(label => (LABELLERS.includes(label) ? setEdits(label) : null), judge) })
    if (!ran(check, run)) continue
    const line = `${refused} verdicts of Labellers judge one edit of a set, not the whole set. They are refused.`
    check(logCount(run, line) === 1, `${name}: the log line "${line}" occurs ${logCount(run, line)} times, not once: ${show(run.logs)}`)
    for (const label of LABELLERS) {
      const count = Number(bare.includes(label))
      check(logCount(run, noVerdictLine(label)) === count, `${name}: the log line "${noVerdictLine(label)}" occurs ${logCount(run, noVerdictLine(label))} times, not ${count}: ${show(run.logs)}`)
    }
    const merged = mergedSets(check, name, run)
    if (!merged) continue
    const want = bare.includes('Labellers 2') ? [] : second
    check(show(merged.map(edit => edit.new_text)) === show(want), `${name}: the merge prompt holds the set edits ${show(merged.map(edit => edit.new_text))}, not ${show(want)}: a set whole, or no edit of it`)
    const other = 'new text from Chief Inspector: Line Inspectors'
    check(run.calls.filter(isMerge)[0].prompt.includes(other), `${name}: the merge prompt leaves out "${other}", the edit of another crew`)
    checkTaken(check, name, run, { 'Labellers 1': [0, 2], 'Labellers 2': [want.length, 2] })
  }
}

// The edits of the equal-set cases. Two Inspectors that pick the same numbers propose equal sets.
const EQUAL_EDITS = [1, 2, 3].map(number => ({ file: 'a.py', old_text: `equal old text ${number}`, new_text: `EQUAL-${number}` }))
const SET_PAIR = ['Labellers 1', 'Wiring Inspectors 1']
const CREW_ORDERINGS = [['ordering A', 'Labellers', 'Wiring Inspectors'], ['ordering B', 'Wiring Inspectors', 'Labellers']]

// The set of one Inspector: the edits of EQUAL_EDITS with these numbers, in this order, with the key SET_KEY.
function equalSet(label, numbers) {
  return numbers.map(number => ({ ...EQUAL_EDITS[number - 1], kind: 'fix', reason: `Edit ${number} of ${label}.`, proof: { kind: 'rule' }, set: SET_KEY }))
}

// One edit of an Inspector that is in no set.
function ownEdit(label) {
  return { file: 'b.py', old_text: ownText(label), new_text: `OWN-FIX of ${label}`, kind: 'fix', reason: `Found by ${label}.`, proof: { kind: 'rule' } }
}

// The reply of the equal-set cases. edits(label) gives the edits of an Inspector, and null gives none. The stub judge
// gives a verdict for each edit in no set of its prompt, with the take of take(edit), and one for each set, which it takes
// when take is true for each edit of the set. edit.inspector holds the label of the Inspector.
function equalReply(edits, take) {
  return (call, keys) => {
    if (keys.includes('edits')) return { ...emptyInspection(call, keys), edits: edits(call.label) || [] }
    if (!keys.includes('verdicts')) return null
    return { ...stubReply(call, keys), ...judged(promptEdits(call.prompt) || [], set => wholeVerdict(set, set.every(take)), edit => setVerdict(edit, take(edit))) }
  }
}

// The times that the prompts of calls hold each edit of EQUAL_EDITS with these numbers.
function heldTimes(calls, numbers) {
  return numbers.map(number => calls.reduce((sum, call) => sum + occurrences(call.prompt, EQUAL_EDITS[number - 1].new_text), 0))
}

// Check the edit_taken value of each Inspector of want, an object of label to value.
function checkTaken(check, name, run, want) {
  const entries = inspectorEntries(run)
  for (const [label, value] of Object.entries(want)) {
    const entry = entries.find(item => item.label === label)
    const got = entry && entry.metrics && entry.metrics.edit_taken
    check(show(got) === show(value), `${name}: "${label}" has edit_taken ${show(got)}, not ${show(value)}`)
  }
}

// Check that one merge runs, and that its prompt holds each edit of EQUAL_EDITS with these numbers times times.
// With credit, each of those edits in the merge prompt lists each Inspector of credit.
function checkMerged(check, name, run, numbers, times, credit = []) {
  const merges = run.calls.filter(isMerge)
  if (merges.length !== 1) {
    check(false, `${name}: one merge expected, got ${show(labels(merges))}`)
    return
  }
  const held = heldTimes(merges, numbers)
  check(held.every(n => n === times), `${name}: the merge prompt holds the edits ${show(numbers.map(n => EQUAL_EDITS[n - 1].new_text))} ${show(held)} times, not ${times} each`)
  for (const edit of (mergeEdits(merges[0].prompt) || []).filter(item => item.new_text.startsWith('EQUAL-'))) {
    const absent = credit.filter(label => !(edit.inspectors || []).includes(label))
    check(absent.length === 0, `${name}: the inspectors of ${edit.new_text} in the merge prompt leave out ${show(absent)}: ${show(edit.inspectors)}`)
  }
}

// The Inspectors of the cases set-same and set-same-rejected: Labellers 1 and Wiring Inspectors 1 propose equal sets, in
// opposite orders. Labellers 2 and Wiring Inspectors 2 propose one edit each, and the judge takes only that of Wiring Inspectors 2.
function pairEdits(label) {
  if (label === 'Labellers 1') return equalSet(label, [1, 2])
  if (label === 'Wiring Inspectors 1') return equalSet(label, [2, 1])
  if (label === 'Labellers 2' || label === 'Wiring Inspectors 2') return [ownEdit(label)]
  return null
}

// Run the Inspectors of pairEdits in each ordering: the crew first judges first, and the crew later reports after that call.
// The set reaches only the judging call of the crew first, and its two edits leave the crew later.
// takeSet(edit) gives the take of each edit of the set. verify(name, run) adds the checks of the case.
async function equalPairRuns(check, takeSet, verify) {
  for (const [name, first, later] of CREW_ORDERINGS) {
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
      turns: call => (CREW_LABELS[later].includes(call.label) ? 10 : 1),
      reply: equalReply(pairEdits, edit => (edit.set ? takeSet(edit) : edit.inspector === 'Wiring Inspectors 2')),
    })
    if (!ran(check, run)) continue
    const firstJudge = run.calls.find(call => call.label === `Chief Inspector: ${first}`)
    const laterJudge = run.calls.find(call => call.label === `Chief Inspector: ${later}`)
    if (!firstJudge || !laterJudge) {
      check(false, `${name}: the judging calls ${show(labels(run.calls.filter(isJudge)))} leave out the ${first} or the ${later}`)
      continue
    }
    check(firstJudge.end < laterJudge.start, `${name}: the judging call of the ${first} does not end before the one of the ${later} starts`)
    const all = heldTimes(run.calls.filter(isJudge), [1, 2])
    check(show(all) === show([1, 1]), `${name}: the judging prompts hold the edits EQUAL-1 and EQUAL-2 of the equal sets ${show(all)} times, not one time each`)
    const own = heldTimes([firstJudge], [1, 2])
    check(show(own) === show([1, 1]), `${name}: the prompt of "${firstJudge.label}" holds EQUAL-1 and EQUAL-2 ${show(own)} times, not the set that reached a judging call first`)
    const line = `2 duplicate edits of ${later} left out.`
    check(logCount(run, line) === 1, `${name}: the log line "${line}" occurs ${logCount(run, line)} times, not once: ${show(run.logs)}`)
    verify(name, run)
  }
}

// Labellers 1 and Wiring Inspectors 1 propose equal sets, and the judge takes the set. One judging call gets the set, and
// each of the two Inspectors gets the full credit. No other Inspector gets credit from the set.
async function setSame(check) {
  await equalPairRuns(check, () => true, (name, run) => {
    checkMerged(check, name, run, [1, 2], 1, SET_PAIR)
    checkTaken(check, name, run, { 'Labellers 1': [2, 2], 'Wiring Inspectors 1': [2, 2], 'Labellers 2': [0, 1], 'Wiring Inspectors 2': [1, 1] })
  })
}

// The sets of set-same, and the judge does not take EQUAL-2. The set is not taken, so no Inspector gets credit from it.
async function setSameRejected(check) {
  await equalPairRuns(check, edit => edit.new_text !== EQUAL_EDITS[1].new_text, (name, run) => {
    const lines = ((run.result || {}).dropped || []).filter(entry => /^Edit [12] of /.test(entry.summary))
    check(lines.length === 2, `${name}: dropped lists ${show(lines)}, not the two edits of the one set that a judge got`)
    checkMerged(check, name, run, [1, 2], 0)
    checkTaken(check, name, run, { 'Labellers 1': [0, 2], 'Wiring Inspectors 1': [0, 2], 'Labellers 2': [0, 1], 'Wiring Inspectors 2': [1, 1] })
  })
}

// Labellers 1 and Labellers 2, of one crew, propose equal sets. The judging prompt holds the set once, and each of them gets the credit.
async function setSameCrew(check) {
  const sets = { 'Labellers 1': [1, 2], 'Labellers 2': [2, 1] }
  const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
    reply: equalReply(label => sets[label] && equalSet(label, sets[label]), () => true),
  })
  if (!ran(check, run)) return
  const judges = run.calls.filter(isJudge)
  check(show(labels(judges)) === show([LABELLERS_JUDGE]), `the judging calls are ${show(labels(judges))}, not only "${LABELLERS_JUDGE}"`)
  const held = heldTimes(judges, [1, 2])
  check(show(held) === show([1, 1]), `the judging prompts hold the edits EQUAL-1 and EQUAL-2 of the equal sets ${show(held)} times, not one time each`)
  const line = '2 duplicate edits of Labellers left out.'
  check(logCount(run, line) === 1, `the log line "${line}" occurs ${logCount(run, line)} times, not once: ${show(run.logs)}`)
  checkMerged(check, 'the run', run, [1, 2], 1, LABELLERS)
  checkTaken(check, 'the run', run, { 'Labellers 1': [2, 2], 'Labellers 2': [2, 2] })
}

// Wiring Inspectors 1, Labellers 1, and Parts Clerks 1 propose equal sets, and the judging call of the Wiring Inspectors returns
// nothing on each try. The set still reaches one judging call that returns, when the other crews report while the failed call
// runs (ordering A), and when they report after it ends (ordering B). In ordering C, each try of that call throws.
async function setSameFailed(check) {
  const sets = { 'Wiring Inspectors 1': [1, 2], 'Labellers 1': [2, 1], 'Parts Clerks 1': [1, 2] }
  const failing = call => call.label === WIRING_JUDGE
  const others = [...CREW_LABELS.Labellers, ...CREW_LABELS['Parts Clerks']]
  const reportEnds = run => ['Labellers', 'Parts Clerks']
    .map(crew => Math.max(...run.calls.filter(call => CREW_LABELS[crew].includes(call.label)).map(call => (call.end === null ? Infinity : call.end))))
  const during = (ends, tries) => ends.every(end => end > tries[0].start && end < tries[0].end)
  const orderings = [
    ['ordering A', 'none', call => (failing(call) ? 20 : others.includes(call.label) ? 5 : 1), during, 'report while the first try runs'],
    ['ordering B', 'none', call => (others.includes(call.label) ? 10 : 1), (ends, tries) => ends.every(end => end > tries[1].end), 'report after the second try ends'],
    ['ordering C', 'fail', call => (failing(call) ? 20 : others.includes(call.label) ? 5 : 1), during, 'report while the first try runs'],
  ]
  for (const [name, hook, turns, timed, when] of orderings) {
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
      turns,
      [hook]: failing,
      reply: equalReply(label => sets[label] && equalSet(label, sets[label]), () => true),
    })
    if (!ran(check, run)) continue
    const tries = run.calls.filter(failing).sort((a, b) => a.start - b.start)
    if (tries.length < 2) {
      check(false, `${name}: "${WIRING_JUDGE}" ran ${tries.length} times, not on each of the 2 tries`)
      continue
    }
    check(timed(reportEnds(run), tries), `${name}: the Labellers and the Parts Clerks do not ${when} of "${WIRING_JUDGE}": ${show(reportEnds(run))}`)
    const judged = run.calls.filter(call => isJudge(call) && !failing(call))
    const held = heldTimes(judged, [1, 2])
    check(show(held) === show([1, 1]),
      `${name}: the judging calls that return ${show(labels(judged))} hold the edits EQUAL-1 and EQUAL-2 ${show(held)} times, not one time each`)
    checkMerged(check, name, run, [1, 2], 1)
    checkTaken(check, name, run, { 'Labellers 1': [2, 2], 'Parts Clerks 1': [2, 2] })
  }
}

// Labellers 1 and Parts Clerks 1 propose equal sets, and the set of Wiring Inspectors 1 shares only some edits with them. The
// set of the Wiring Inspectors stays, and its Inspector gets credit only from its own set. Runs 1 and 2 have sets of two
// edits that share one. In runs 3 and 4, the set of the Wiring Inspectors is a part of the other set. The judge does not take
// the set of the Wiring Inspectors in runs 1 and 3, and not the other set in runs 2 and 4. Each run has two orderings:
// the Wiring Inspectors report first, or they report after the other crews.
async function setOverlap(check) {
  // Each shape: its name, the numbers of the equal sets, the numbers of the set of the Wiring Inspectors, and whether the judge takes it.
  const shapes = [['run 1', [1, 2], [1, 3], false], ['run 2', [1, 2], [1, 3], true], ['run 3', [1, 2, 3], [1, 2], false], ['run 4', [1, 2, 3], [1, 2], true]]
  const runs = shapes.flatMap(([name, ...rest]) => [[`${name}, Wiring Inspectors first`, true, ...rest], [`${name}, Wiring Inspectors last`, false, ...rest]])
  const late = [...CREW_LABELS.Labellers, ...CREW_LABELS['Parts Clerks']]
  for (const [name, wiringFirst, equal, wiring, wiringTaken] of runs) {
    const sets = { 'Labellers 1': equal, 'Parts Clerks 1': [...equal].reverse(), 'Wiring Inspectors 1': wiring }
    const run = await runWorkflow(oneDiff({ workers: workers(9) }), {
      turns: call => ((wiringFirst ? late : CREW_LABELS['Wiring Inspectors']).includes(call.label) ? 10 : 1),
      reply: equalReply(label => sets[label] && equalSet(label, sets[label]), edit => (edit.inspector === 'Wiring Inspectors 1') === wiringTaken),
    })
    if (!ran(check, run)) continue
    const starts = run.calls.filter(isJudge).map(call => [call.label === WIRING_JUDGE, call.start])
    const wiringStart = (starts.find(([own]) => own) || [])[1]
    const otherStarts = starts.filter(([own]) => !own).map(([, start]) => start)
    check(wiringStart !== undefined && otherStarts.every(start => (start > wiringStart) === wiringFirst),
      `${name}: the judging calls start in the order ${show(run.calls.filter(isJudge).map(call => [call.label, call.start]))}, not the order of the run`)
    const numbers = [1, 2, 3]
    const want = numbers.map(number => Number(equal.includes(number)) + Number(wiring.includes(number)))
    const held = heldTimes(run.calls.filter(isJudge), numbers)
    check(show(held) === show(want), `${name}: the judging prompts hold the edits EQUAL-1 to EQUAL-3 ${show(held)} times, not ${show(want)}: one set of the equal sets, and the set of the Wiring Inspectors`)
    const judge = run.calls.find(call => call.label === WIRING_JUDGE)
    const own = judge ? heldTimes([judge], wiring) : []
    check(own.length > 0 && own.every(n => n === 1), `${name}: the prompt of "${WIRING_JUDGE}" holds the edits of its own set ${show(own)} times, not one time each`)
    const full = (size, taken) => [taken ? size : 0, size]
    checkTaken(check, name, run, {
      'Labellers 1': full(equal.length, !wiringTaken), 'Parts Clerks 1': full(equal.length, !wiringTaken), 'Wiring Inspectors 1': full(wiring.length, wiringTaken),
    })
  }
}

// The reply of a stub Reviewer that reports no finding.
function noFindings(call, keys) {
  return keys.includes('change_verdict') ? { ...stubReply(call, keys), findings: [] } : null
}

// A review shift: both Labellers report no finding, so their crew gets no verifying call.
// Wiring Inspectors 2 reports no finding too, and its crew still gets its call for the finding of Wiring Inspectors 1.
async function reviewCrewNoFinding(check) {
  const silent = [...LABELLERS, 'Wiring Inspectors 2']
  const run = await runWorkflow(review(), { reply: (call, keys) => silent.includes(call.label) ? noFindings(call, keys) : null })
  if (!ran(check, run)) return
  check(count(run.calls, LABELLERS_JUDGE) === 0,
    `the Labellers reported no finding, and "${LABELLERS_JUDGE}" ran ${count(run.calls, LABELLERS_JUDGE)} times`)
  const verifying = labels(run.calls.filter(isVerify)).sort()
  check(show(verifying) === show(OTHER_CREW_CALLS), `the verifying calls are ${show(verifying)}, not ${show(OTHER_CREW_CALLS)}`)
  const findings = run.calls.filter(isFindings)
  check(findings.length === 1, `the findings call ran ${findings.length} times, not once`)
  checkNoneTaken(check, 'the review', run, LABELLERS)
  const result = run.result || {}
  check(show(result.missing_inspectors) === show([]), `missing_inspectors is ${show(result.missing_inspectors)}, not empty`)
  const line = 'Labellers reported nothing to verify.'
  check(logCount(run, line) === 1, `the log line "${line}" occurs ${logCount(run, line)} times, not once: ${show(run.logs)}`)
}

// A review shift where no Reviewer reports a finding: no verifying call, and the findings call still runs once.
async function reviewNoFinding(check) {
  const run = await runWorkflow(review(), { reply: noFindings })
  if (!ran(check, run)) return
  const verifying = run.calls.filter(isVerify)
  check(verifying.length === 0, `no Reviewer reported a finding, and verifying calls ran: ${show(labels(verifying))}`)
  const findings = run.calls.filter(isFindings)
  check(findings.length === 1, `the findings call ran ${findings.length} times, not once`)
  if (findings.length) {
    const kept = titled(findings[0].prompt)
    check(show(kept) === show([]), `the prompt of the findings call holds the kept findings ${show(kept)}, not an empty list`)
  }
  const result = run.result || {}
  check(result.rejected === 0, `the result has rejected ${show(result.rejected)}, not 0`)
  checkNoneTaken(check, 'the review', run, Object.values(CREW_LABELS).flat())
  const chiefs = (result.worker_reports || []).filter(entry => entry.role === 'chief-inspector')
  check(chiefs.length === 1, `${chiefs.length} entries with the role chief-inspector, not 1 from the findings call`)
  check(show(result.workers_not_run) === show([]), `workers_not_run is ${show(result.workers_not_run)}, not empty`)
}

// The crew that the key validation adds, and its judging or verifying call in part 2.
const TEST_ENGINEERS = 'Test Engineers'
const PART_TWO_JUDGE = `Part 2: Chief Inspector: ${TEST_ENGINEERS}`

// Two parts. Entry i of own is the specialties of part i + 1, or null for a part with none.
function partCrews(extra, own = [null, ['validation']]) {
  const entries = [part(1, 201, 1), part(2, 200, 1)].map((entry, index) => own[index] ? { ...entry, specialties: own[index] } : entry)
  return { ...BASE, parts: entries, ...extra }
}

function partCalls(run, number) {
  return run.calls.filter(call => call.label.startsWith(`Part ${number}: `))
}

// The personnel file that the prompt of a call names.
function workerOf(call) {
  return (call.prompt.match(/Your personnel file is (\S+)\. Read it first/) || [])[1]
}

// Check that part number starts want Inspector calls of the agent type, each with its own worker of the shift.
function checkPartCalls(check, name, run, number, want, agentType, staff) {
  const own = partCalls(run, number).filter(call => call.agentType === agentType)
  check(own.length === want, `${name}: part ${number} starts ${own.length} Inspector calls, not ${want}: ${show(labels(own))}`)
  const named = new Set(own.map(workerOf))
  check(named.size === own.length && [...named].every(worker => staff.includes(worker)),
    `${name}: the Inspector calls of part ${number} name the workers ${show([...named])}, not ${own.length} different workers of the shift`)
}

// Check that no label of part number starts with a crew of crews.
function checkNoCrew(check, name, run, number, crews) {
  const found = labels(partCalls(run, number)).filter(label => crews.some(crew =>
    label.startsWith(`Part ${number}: ${crew}`) || label === `Part ${number}: Chief Inspector: ${crew}`))
  check(found.length === 0, `${name}: part ${number} runs calls of ${show(crews)}, a crew of another part: ${show(found)}`)
}

// Check that each label of the run occurs once, so no crew runs twice in one part.
function checkNoRepeat(check, name, run) {
  const repeated = labels(run.calls).filter((label, index, all) => all.indexOf(label) !== index)
  check(repeated.length === 0, `${name}: these labels run more than once: ${show(repeated)}`)
}

// A crew that the specialties of a part add works only in that part. The shift staffs each crew once.
async function partCrewsShift(check) {
  const first = await runWorkflow(partCrews({ workers: workers(11) }))
  if (ran(check, first)) {
    checkPartCalls(check, 'run 1', first, 1, 9, 'binc:inspector', workers(11).inspector)
    checkPartCalls(check, 'run 1', first, 2, 11, 'binc:inspector', workers(11).inspector)
    checkNoCrew(check, 'run 1', first, 1, [TEST_ENGINEERS])
    check(count(first.calls, PART_TWO_JUDGE) === 1, `run 1: the label "${PART_TWO_JUDGE}" ran ${count(first.calls, PART_TWO_JUDGE)} times, not once`)
    const engineers = first.calls.filter(call => /^Part 2: Test Engineers \d$/.test(call.label))
    check(engineers.length === 2 && engineers.every(call => call.prompt.includes(part(2).diffFile)),
      `run 1: the Test Engineers calls of part 2 are ${show(labels(engineers))}, not 2 calls on the diff ${part(2).diffFile}`)
    const result = first.result || {}
    const entries = (result.worker_reports || []).filter(entry => entry.label.startsWith(TEST_ENGINEERS))
    check(entries.length === 2 && entries.every(entry => entry.part === 2),
      `run 1: the entries of the Test Engineers are ${show(entries.map(entry => [entry.label, entry.part]))}, not 2 entries of part 2`)
    check(show(result.workers_not_run) === show([]), `run 1: workers_not_run is ${show(result.workers_not_run)}, not empty`)
  }

  // Each part adds its own crew: Test Engineers in part 1, Gate Guards in part 2.
  const second = await runWorkflow(partCrews({ workers: workers(13) }, [['validation'], ['security']]))
  if (ran(check, second)) {
    for (const number of [1, 2]) checkPartCalls(check, 'run 2', second, number, 11, 'binc:inspector', workers(13).inspector)
    checkNoCrew(check, 'run 2', second, 1, ['Gate Guards'])
    checkNoCrew(check, 'run 2', second, 2, [TEST_ENGINEERS])
    check(show((second.result || {}).workers_not_run) === show([]), `run 2: workers_not_run is ${show((second.result || {}).workers_not_run)}, not empty`)
  }

  // A key of a part that args.specialties or the defaults already hold adds no crew and no worker.
  const third = await runWorkflow(partCrews({ specialties: ['validation'], workers: workers(11) }, [['validation'], ['docs']]))
  if (ran(check, third)) {
    for (const number of [1, 2]) checkPartCalls(check, 'run 3', third, number, 11, 'binc:inspector', workers(11).inspector)
    checkNoRepeat(check, 'run 3', third)
  }

  // Plan mode runs no specialty crew, also with the specialties of a part.
  const fourth = await runWorkflow(partCrews({ mode: 'plan', workers: workers(3) }))
  if (ran(check, fourth)) {
    const crews = labels(fourth.calls).filter(label => label.includes(TEST_ENGINEERS))
    check(crews.length === 0, `run 4: a specialty crew of a part ran in plan mode: ${show(crews)}`)
  }

  // Two parts that name the same key staff one crew, and the crew works in each part.
  const fifth = await runWorkflow(partCrews({ workers: workers(11) }, [['validation'], ['validation']]))
  if (ran(check, fifth)) {
    for (const number of [1, 2]) {
      checkPartCalls(check, 'run 5', fifth, number, 11, 'binc:inspector', workers(11).inspector)
      const judge = `Part ${number}: Chief Inspector: ${TEST_ENGINEERS}`
      check(count(fifth.calls, judge) === 1, `run 5: the label "${judge}" ran ${count(fifth.calls, judge)} times, not once`)
    }
    checkNoRepeat(check, 'run 5', fifth)
    check(show((fifth.result || {}).workers_not_run) === show([]), `run 5: workers_not_run is ${show((fifth.result || {}).workers_not_run)}, not empty`)
  }
}

// Check that the run throws a message with each text of texts, before any agent call.
function checkThrows(check, name, run, texts) {
  if (!run.error) {
    check(false, `${name}: the workflow does not throw`)
    return
  }
  for (const text of texts) check(run.error.message.includes(text), `${name}: the message does not hold "${text}": ${run.error.message}`)
  check(run.calls.length === 0, `${name}: ${run.calls.length} agent calls ran before the throw`)
}

async function partCrewUnknown(check) {
  checkThrows(check, 'a part with the key validaton', await runWorkflow(partCrews({ workers: workers(11) }, [null, ['validaton']])),
    ['Unknown specialties', 'validaton'])
}

// The limit applies to the union of the defaults, args.specialties, and the specialties of each part.
async function partCrewLimit(check) {
  const limit = 'At most 6 specialties, got 7.'
  checkThrows(check, 'run 1, part 2 adds a seventh key',
    await runWorkflow(partCrews({ specialties: ['logic', 'errors', 'security'], workers: workers(17) })), [limit])
  checkThrows(check, 'run 2, each part adds one key',
    await runWorkflow(partCrews({ specialties: ['logic', 'errors'], workers: workers(17) }, [['validation'], ['security']])), [limit])
  const third = await runWorkflow(partCrews({ specialties: ['logic', 'errors'], workers: workers(15) }))
  if (ran(check, third)) {
    checkPartCalls(check, 'run 3', third, 1, 13, 'binc:inspector', workers(15).inspector)
    checkPartCalls(check, 'run 3', third, 2, 15, 'binc:inspector', workers(15).inspector)
  }
}

// The shift of part-crews needs 11 Inspectors. 9 leaves out the crew of part 2, and 13 counts it twice.
async function partCrewWorkers(check) {
  for (const staffed of [9, 13]) {
    checkThrows(check, `${staffed} workers`, await runWorkflow(partCrews({ workers: workers(staffed) })),
      [`args.workers.inspector must list 11 workers for this shift, got ${staffed}`])
  }
}

// A review shift gives each part its own crews too, also for a stack of branches.
async function partCrewsReview(check) {
  const first = await runWorkflow(partCrews({ mode: 'review', workers: workers(11) }))
  if (ran(check, first)) {
    checkPartCalls(check, 'run 1', first, 1, 9, REVIEWER, workers(11).inspector)
    checkPartCalls(check, 'run 1', first, 2, 11, REVIEWER, workers(11).inspector)
    checkNoCrew(check, 'run 1', first, 1, [TEST_ENGINEERS])
    check(count(first.calls, PART_TWO_JUDGE) === 1, `run 1: the label "${PART_TWO_JUDGE}" ran ${count(first.calls, PART_TWO_JUDGE)} times, not once`)
    const findings = first.calls.filter(isFindings)
    if (findings.length === 1) {
      const titles = titled(findings[0].prompt).map(item => item.title)
      check(titles.includes(findingOf(PART_TWO_JUDGE).title), `run 1: the findings call does not get the kept finding of "${PART_TWO_JUDGE}": ${show(titles)}`)
    } else {
      check(false, `run 1: the findings call ran ${findings.length} times, not once`)
    }
    const result = first.result || {}
    const entries = inspectorEntries(first).filter(entry => entry.label.startsWith(TEST_ENGINEERS))
      .map(entry => [entry.label, entry.part, (entry.metrics || {}).edit_taken])
    const want = [[`${TEST_ENGINEERS} 1`, 2, [1, 1]], [`${TEST_ENGINEERS} 2`, 2, [0, 1]]]
    check(show(entries) === show(want), `run 1: the entries of the Test Engineers are ${show(entries)}, not ${show(want)}`)
    check(show(result.workers_not_run) === show([]), `run 1: workers_not_run is ${show(result.workers_not_run)}, not empty`)
  }

  // A part of a stack holds specialties next to branch, repo, and base. The Stack Reviewer stays in part 1.
  const args = stack(12, ['feat-a', 'feat-b'])
  args.parts[1] = { ...args.parts[1], specialties: ['validation'] }
  const second = await runWorkflow(args)
  if (ran(check, second)) {
    checkPartCalls(check, 'run 2', second, 1, 10, REVIEWER, workers(12).inspector)
    checkPartCalls(check, 'run 2', second, 2, 11, REVIEWER, workers(12).inspector)
    checkNoCrew(check, 'run 2', second, 1, [TEST_ENGINEERS])
    check(count(second.calls, 'Part 1: Stack Reviewer') === 1, `run 2: the label "Part 1: Stack Reviewer" ran ${count(second.calls, 'Part 1: Stack Reviewer')} times, not once`)
    check(count(second.calls, PART_TWO_JUDGE) === 1, `run 2: the label "${PART_TWO_JUDGE}" ran ${count(second.calls, PART_TWO_JUDGE)} times, not once`)
    const engineer = second.calls.find(call => call.label === `Part 2: ${TEST_ENGINEERS} 1`)
    if (!engineer) {
      check(false, `run 2: no call has the label "Part 2: ${TEST_ENGINEERS} 1": ${show(labels(second.calls))}`)
    } else {
      for (const text of ['/t/b', 'b1', 'feat-b']) check(engineer.prompt.includes(text), `run 2: the prompt of "${engineer.label}" does not hold "${text}"`)
    }
  }
}

const CASES = [
  ['guards', guards],
  ['dedupe', dedupe],
  ['dedupe-failed-judge', dedupeFailedJudge],
  ['single', single],
  ['branch', branch],
  ['history-mode', historyMode],
  ['plan-mode', planMode],
  ['retry', retry],
  ['parts-order', partsOrder],
  ['same-file', sameFile],
  ['lost-review', lostReview],
  ['crew-model', crewModel],
  ['crew-unknown', crewUnknown],
  ['chief-summary', chiefSummary],
  ['report-limit', reportLimit],
  ['reorder-groups', reorderGroups],
  ['green-gate', greenGate],
  ['review-mode', reviewMode],
  ['review-stack', reviewStack],
  ['nothing-to-judge', nothingToJudge],
  ['notes-without-call', notesWithoutCall],
  ['missing-work-judged', missingWorkJudged],
  ['missing-work-no-source', missingWorkNoSource],
  ['set-taken', setTaken],
  ['set-partial', setPartial],
  ['set-duplicate', setDuplicate],
  ['set-key-missing', setKeyMissing],
  ['set-order', setOrder],
  ['set-whole', setWhole],
  ['set-rival', setRival],
  ['set-edit-verdict', setEditVerdict],
  ['set-same', setSame],
  ['set-same-rejected', setSameRejected],
  ['set-same-crew', setSameCrew],
  ['set-same-failed', setSameFailed],
  ['set-overlap', setOverlap],
  ['design-finding-judged', designFindingJudged],
  ['review-crew-no-finding', reviewCrewNoFinding],
  ['review-no-finding', reviewNoFinding],
  ['part-crews', partCrewsShift],
  ['part-crew-unknown', partCrewUnknown],
  ['part-crew-limit', partCrewLimit],
  ['part-crew-workers', partCrewWorkers],
  ['part-crews-review', partCrewsReview],
]

function withTimeout(promise) {
  let timer
  const limit = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`the case did not end in ${CASE_TIMEOUT_MS} ms`)), CASE_TIMEOUT_MS)
  })
  return Promise.race([promise, limit]).finally(() => clearTimeout(timer))
}

// Run the case with this name in this thread, and return its problems.
async function caseProblems(name) {
  const [, run] = CASES.find(([caseName]) => caseName === name)
  const problems = []
  const check = (condition, detail) => {
    if (!condition) problems.push(detail)
  }
  try {
    await withTimeout(run(check))
  } catch (error) {
    problems.push(`the case throws ${error && error.stack ? error.stack.split('\n')[0] : error}`)
  }
  return problems
}

// Run the case with this name in a worker thread, and return its problems. A wrong build can loop on promises that are
// already settled. That loop blocks each timer of its thread, so the timer of this thread stops the worker.
function caseInWorker(name) {
  return new Promise(resolve => {
    const worker = new Worker(__filename, { workerData: { name } })
    let timer = null
    const finish = problems => {
      clearTimeout(timer)
      worker.terminate()
      resolve(problems)
    }
    timer = setTimeout(() => finish([`the case did not end in ${WORKER_TIMEOUT_MS} ms, and its own time limit did not stop it`]), WORKER_TIMEOUT_MS)
    worker.on('message', finish)
    worker.on('error', error => finish([`the worker throws ${error && error.message}`]))
    worker.on('exit', code => finish([`the worker exits with code ${code} and no result`]))
  })
}

async function main() {
  const failed = []
  for (const [name] of CASES) {
    const problems = await caseInWorker(name)
    if (problems.length) failed.push(name)
    for (const problem of problems) console.error(`qc_workflow: FAIL ${name}: ${problem}`)
  }
  if (failed.length) {
    console.error(`qc_workflow: selftest failed: ${failed.join(', ')}`)
    process.exitCode = 1
    return
  }
  console.log('qc_workflow: selftest passed')
}

if (isMainThread) main()
else caseProblems(workerData.name).then(problems => parentPort.postMessage(problems))
