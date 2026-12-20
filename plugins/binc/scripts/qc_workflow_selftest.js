#!/usr/bin/env node
// Self-test of skills/qc/workflow.js: the review calls and merges of a QC shift, the prompts, the worker reports, and the model of each crew.
// It runs the workflow with stub agents, and uses only the modules of node.
// Usage: node qc_workflow_selftest.js

'use strict'

const fs = require('fs')
const path = require('path')

const WORKFLOW = path.join(__dirname, '..', 'skills', 'qc', 'workflow.js')
// A wrong build can wait forever, so each case has a time limit.
const CASE_TIMEOUT_MS = 10000
const MERGE_LABEL = 'Chief Inspector: merge'
const GREEN_LABEL = 'Chief Inspector: Green'
const GREEN_COMMAND = 'sh /q/green.sh'
const GREEN_FAILED = 'Green failed. No crew is judged, and no edit is applied.'
const GREEN_NOTHING = 'The Green call returned nothing.'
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

function isJudge(call) {
  return call.label.includes('Chief Inspector: ') && !isMerge(call) && !isGreen(call)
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
  return `${crew} 1`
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
// Each call records a start number and an end number from one counter.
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
      prompt, start: ++counter, end: null,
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
]

function withTimeout(promise) {
  let timer
  const limit = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`the case did not end in ${CASE_TIMEOUT_MS} ms`)), CASE_TIMEOUT_MS)
  })
  return Promise.race([promise, limit]).finally(() => clearTimeout(timer))
}

async function main() {
  const failed = []
  for (const [name, run] of CASES) {
    const problems = []
    const check = (condition, detail) => {
      if (!condition) problems.push(detail)
    }
    try {
      await withTimeout(run(check))
    } catch (error) {
      problems.push(`the case throws ${error && error.stack ? error.stack.split('\n')[0] : error}`)
    }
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

main()
