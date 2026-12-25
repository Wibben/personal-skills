#!/usr/bin/env node
// Self-test of skills/finance/workflows/probes.js with stub agents. It starts no real (paid) agent.
// Usage: node probes_selftest.js
// Set PROBES_WORKFLOW or FINANCE_SKILL to test another copy of probes.js or SKILL.md.

'use strict'

const fs = require('fs')
const path = require('path')
const { Worker, isMainThread, parentPort, workerData } = require('worker_threads')

const FINANCE = path.join(__dirname, '..', 'skills', 'finance')
const WORKFLOW = process.env.PROBES_WORKFLOW || path.join(FINANCE, 'workflows', 'probes.js')
const SKILL = process.env.FINANCE_SKILL || path.join(FINANCE, 'SKILL.md')
// Each case runs in a worker thread. A wrong build can loop on promises that are already settled, and that loop
// blocks each timer of its thread, so the main thread stops a worker that runs past WORKER_TIMEOUT_MS.
const CASE_TIMEOUT_MS = 1000
const WORKER_TIMEOUT_MS = 2000
// The event-loop turns of one stub agent call, so calls that start together are in flight together.
const AGENT_TURNS = 3
const DATE = '2026-12-24'
const FIELDS = ['id', 'role', 'model', 'effort', 'folder']
const REPLY_KEYS = ['done', 'findings', 'root_cause', 'verdicts']

// One entry of runs in runs.json, as binc finance probe prepare writes it.
function probeRun(role, model, number, effort = 'medium') {
  const id = `${role}/${model}-${number}`
  return { id, role, model, effort, folder: `/state/probes/${DATE}/${id}` }
}

// The 12 runs of one role: 4 models and 3 runs each. No folder is a prefix of another.
function roleRuns(role, effort = 'medium') {
  return ['fable', 'opus', 'sonnet', 'haiku'].flatMap(model => [1, 2, 3].map(n => probeRun(role, model, n, effort)))
}

// The reply of the stub agent of a run. Each run gets a reply of its own, so a mixed-up answer shows.
function replyOf(run) {
  return {
    findings: [{ file: 'peb_report.py', line: 10 + run.id.length, defect: `a defect of ${run.id}` }],
    verdicts: [{ id: `edit of ${run.id}`, take: true }],
    root_cause: { file: 'peb_store.py', line: run.id.length },
    done: true,
  }
}

// The clock and the random numbers throw in a real Workflow script, so they throw here too.
function withoutClock() {
  const realNow = Date.now
  const realRandom = Math.random
  Date.now = () => { throw new Error('Date.now() is not available in a Workflow script') }
  Math.random = () => { throw new Error('Math.random() is not available in a Workflow script') }
  return () => {
    Date.now = realNow
    Math.random = realRandom
  }
}

// Run the workflow once with stub hooks, and return {result, error, calls, logs, meta}.
// stub.none(run) returns true for a run whose agent returns nothing. stub.fail(run) returns true for a run whose
// agent throws. stub.reply(run) gives a reply in place of replyOf(run). The stub finds the run of a call from the
// run folder in its prompt.
async function runWorkflow(args, stub = {}) {
  const text = fs.readFileSync(WORKFLOW, 'utf8').replace('export const meta', 'var meta')
  const body = `try {\n${text}\n} finally {\n  captured.meta = typeof meta === 'undefined' ? undefined : meta\n}`
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
  const workflow = new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', 'captured', body)
  const known = args && Array.isArray(args.runs) ? args.runs.filter(run => run && typeof run.folder === 'string') : []
  const calls = []
  const logs = []
  const captured = {}
  let counter = 0

  async function agent(prompt, options = {}) {
    const call = {
      prompt: String(prompt), label: options.label, agentType: options.agentType, model: options.model,
      effort: options.effort, schema: options.schema, start: ++counter, end: null,
    }
    calls.push(call)
    for (let turn = 0; turn < AGENT_TURNS; turn++) await new Promise(resolve => setImmediate(resolve))
    call.end = ++counter
    const run = known.find(entry => call.prompt.includes(entry.folder))
    if (run && stub.fail && stub.fail(run)) throw new Error(`stub failure of ${run.id}`)
    if (run && stub.none && stub.none(run)) return null
    if (run && stub.reply) return stub.reply(run)
    return run ? replyOf(run) : { done: true }
  }

  // A thunk that throws gives null, and the call never rejects, as in the Workflow tool.
  function parallel(thunks) {
    return Promise.all(thunks.map(thunk => (async () => thunk())().catch(() => null)))
  }

  const restore = withoutClock()
  let result = null
  let error = null
  try {
    result = await workflow(args, agent, parallel, () => {}, message => logs.push(String(message)), captured)
  } catch (thrown) {
    error = thrown
  } finally {
    restore()
  }
  return { result, error, calls, logs, meta: captured.meta }
}

// The entry of result.runs for each id, or a problem when the result has no list runs.
function answersById(result) {
  const runs = result && Array.isArray(result.runs) ? result.runs : null
  const byId = {}
  for (const entry of runs || []) {
    if (entry && typeof entry.id === 'string') (byId[entry.id] = byId[entry.id] || []).push(entry)
  }
  return { runs, byId }
}

function same(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}

function threw(check, outcome, what) {
  check(outcome.error !== null, `${what}: the workflow does not throw`)
  check(outcome.calls.length === 0, `${what}: the workflow starts ${outcome.calls.length} agents before it throws`)
  if (outcome.error) {
    const name = outcome.error.constructor && outcome.error.constructor.name
    check(name !== 'TypeError' && Boolean(outcome.error.message),
      `${what}: the workflow crashes with ${name}: ${outcome.error.message}, not with an error of its own check`)
  }
}

async function argsMissing(check) {
  threw(check, await runWorkflow(undefined), 'no args')
  threw(check, await runWorkflow({}), 'args with no runs')
}

async function runsEmpty(check) {
  threw(check, await runWorkflow({ runs: [] }), 'an empty args.runs')
}

async function runsWrongType(check) {
  threw(check, await runWorkflow({ runs: 'inspector/opus-1' }), 'args.runs as a string')
  threw(check, await runWorkflow({ runs: { id: 'inspector/opus-1' } }), 'args.runs as an object')
}

async function runFieldMissing(check) {
  // The bad run is the second run, so a check of the first run only does not find it.
  for (const field of FIELDS) {
    const bad = probeRun('inspector', 'sonnet', 2)
    delete bad[field]
    threw(check, await runWorkflow({ runs: [probeRun('inspector', 'opus', 1), bad] }), `a run with no ${field}`)
  }
  threw(check, await runWorkflow({ runs: [probeRun('inspector', 'opus', 1), null] }), 'a run that is null')
}

async function agentPerRun(check) {
  // Each role, and within a role runs of other models and efforts, so no run takes the values of another run.
  for (const role of ['machinist', 'toolmaker', 'inspector', 'chief-inspector', 'technician']) {
    const runs = [probeRun(role, 'fable', 1, 'high'), probeRun(role, 'sonnet', 2, 'medium'), probeRun(role, 'haiku', 3, 'low')]
    const { calls, error } = await runWorkflow({ runs })
    check(error === null, `${role}: the workflow throws ${error && error.message}`)
    check(calls.length === runs.length, `${role}: the workflow starts ${calls.length} agents for ${runs.length} runs`)
    for (const run of runs) {
      const mine = calls.filter(call => call.prompt.includes(run.folder))
      check(mine.length === 1, `${run.id}: ${mine.length} agent calls name its folder, not 1`)
      const call = mine[0]
      if (!call) continue
      check(call.agentType === `binc:${role}`, `${run.id}: the agent type is ${call.agentType}, not binc:${role}`)
      check(call.model === run.model, `${run.id}: the model is ${call.model}, not ${run.model}`)
      check(call.effort === run.effort, `${run.id}: the effort is ${call.effort}, not ${run.effort}`)
      check(call.label === `Probe: ${run.id}`, `${run.id}: the label is ${JSON.stringify(call.label)}, not "Probe: ${run.id}"`)
    }
  }
}

async function promptOfRun(check) {
  const runs = [probeRun('technician', 'opus', 1), probeRun('technician', 'haiku', 2)]
  const { calls } = await runWorkflow({ runs })
  check(calls.length === 2, `the workflow starts ${calls.length} agents for 2 runs`)
  for (const call of calls) {
    const own = runs.filter(run => call.prompt.includes(run.folder))
    check(own.length === 1, `the prompt of ${call.label} names ${own.length} run folders, not 1`)
    const run = own[0]
    if (!run) continue
    const escaped = run.folder.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    check(new RegExp(`cd\\s+["']?${escaped}["']?`).test(call.prompt),
      `${run.id}: the prompt does not tell the agent to start each Bash command with cd ${run.folder}`)
    check(call.prompt.includes('BRIEF.md'), `${run.id}: the prompt does not name BRIEF.md`)
    check(/probe/i.test(call.prompt), `${run.id}: the prompt does not say that the run is a probe`)
    check(/personnel file/i.test(call.prompt), `${run.id}: the prompt does not say that the probe has no personnel file`)
    check(!/undefined|\[object Object\]/.test(call.prompt), `${run.id}: the prompt holds an unset value`)
  }
}

function schemaOf(check, calls) {
  check(calls.length > 0, 'the workflow starts no agent')
  for (const call of calls) {
    check(call.schema && call.schema.type === 'object' && call.schema.properties,
      `${call.label}: the call has no schema of type object`)
  }
  return (calls[0] && calls[0].schema) || {}
}

async function schemaKeys(check) {
  const { calls } = await runWorkflow({ runs: [probeRun('inspector', 'opus', 1), probeRun('inspector', 'haiku', 2)] })
  const schema = schemaOf(check, calls)
  const props = schema.properties || {}
  check(same(Object.keys(props).sort(), REPLY_KEYS),
    `the reply keys are ${JSON.stringify(Object.keys(props).sort())}, not ${JSON.stringify(REPLY_KEYS)}`)
  check(same(schema.required, ['done']), `the required keys are ${JSON.stringify(schema.required)}, not ["done"]`)
  check((props.findings || {}).type === 'array', 'findings is not an array')
  check((props.verdicts || {}).type === 'array', 'verdicts is not an array')
  check((props.root_cause || {}).type === 'object', 'root_cause is not an object')
}

// The forms that binc finance probe score reads: findings {file, line, defect}, verdicts {id, take}, and
// root_cause {file, line}, with line an integer and take a boolean.
async function schemaForms(check) {
  const { calls } = await runWorkflow({ runs: [probeRun('chief-inspector', 'opus', 1)] })
  const props = schemaOf(check, calls).properties || {}
  const finding = ((props.findings || {}).items || {}).properties || {}
  const verdict = ((props.verdicts || {}).items || {}).properties || {}
  const cause = (props.root_cause || {}).properties || {}
  check(['file', 'line', 'defect'].every(key => key in finding), `a finding has ${JSON.stringify(Object.keys(finding))}`)
  check((finding.line || {}).type === 'integer', 'the line of a finding is not an integer')
  check(['id', 'take'].every(key => key in verdict), `a verdict has ${JSON.stringify(Object.keys(verdict))}`)
  check((verdict.take || {}).type === 'boolean', 'the take of a verdict is not a boolean')
  check(['file', 'line'].every(key => key in cause), `root_cause has ${JSON.stringify(Object.keys(cause))}`)
  check((cause.line || {}).type === 'integer', 'the line of root_cause is not an integer')
}

// Assert that result.runs holds one {id, answer} for each run, with answer the reply, or null for a run in empty.
function checkAnswers(check, result, runs, empty = []) {
  const { runs: given, byId } = answersById(result)
  check(given !== null, `the workflow returns ${JSON.stringify(result)}, with no list runs`)
  if (given === null) return
  check(given.length === runs.length, `result.runs has ${given.length} entries for ${runs.length} runs`)
  for (const run of runs) {
    const entries = byId[run.id] || []
    check(entries.length === 1, `result.runs has ${entries.length} entries with the id ${run.id}, not 1`)
    const entry = entries[0]
    if (!entry) continue
    check('answer' in entry, `the entry of ${run.id} has no key answer`)
    const expected = empty.includes(run.id) ? null : replyOf(run)
    check(same(entry.answer, expected) && (expected !== null || entry.answer === null),
      `the answer of ${run.id} is ${JSON.stringify(entry.answer)}, not ${JSON.stringify(expected)}`)
  }
}

async function answersOfRuns(check) {
  const runs = roleRuns('inspector')
  const { result, error } = await runWorkflow({ runs })
  check(error === null, `the workflow throws ${error && error.message}`)
  checkAnswers(check, result, runs)
}

async function agentNothing(check) {
  const runs = roleRuns('machinist').slice(0, 4)
  const { result, error, calls } = await runWorkflow({ runs }, { none: run => run.id === runs[1].id })
  check(error === null, `the workflow throws ${error && error.message}`)
  check(calls.length === runs.length, `the workflow starts ${calls.length} agents for ${runs.length} runs, not one each`)
  check(calls.every(call => call.agentType === 'binc:machinist'), 'a run is started again as another agent type')
  checkAnswers(check, result, runs, [runs[1].id])
}

async function agentThrows(check) {
  const runs = roleRuns('toolmaker').slice(0, 4)
  const { result, error, calls } = await runWorkflow({ runs }, { fail: run => run.id === runs[2].id })
  check(error === null, `the workflow throws ${error && error.message}`)
  check(calls.length === runs.length, `the workflow starts ${calls.length} agents for ${runs.length} runs, not one each`)
  check(calls.every(call => call.agentType === 'binc:toolmaker'), 'a failed run is started again as another agent type')
  checkAnswers(check, result, runs, [runs[2].id])
}

// Assert that each agent call starts before the first call ends, so the calls are in flight together.
function checkTogether(check, calls) {
  const firstEnd = Math.min(...calls.map(call => call.end))
  const late = calls.filter(call => call.start > firstEnd)
  check(late.length === 0, `${late.length} of ${calls.length} agents start only after another agent ends`)
}

async function runsTogether(check) {
  const runs = roleRuns('technician')
  const { calls } = await runWorkflow({ runs })
  check(calls.length === runs.length, `the workflow starts ${calls.length} agents for ${runs.length} runs`)
  checkTogether(check, calls)
}

async function metaOfWorkflow(check) {
  const { meta } = await runWorkflow({ runs: [probeRun('inspector', 'opus', 1)] })
  check(meta && typeof meta === 'object', 'the workflow has no export const meta')
  check(meta && typeof meta.name === 'string' && meta.name.length > 0, 'meta has no name')
  check(meta && typeof meta.description === 'string' && meta.description.length > 0, 'meta has no description')
}

async function runFieldInvalid(check) {
  // A run that is not an object, and a field that is an empty text or not a text, count as missing.
  const runs = good => [probeRun('inspector', 'opus', 1), good]
  threw(check, await runWorkflow({ runs: runs('inspector/sonnet-2') }), 'a run that is a string')
  for (const field of FIELDS) {
    for (const value of ['', 5, { name: field }]) {
      const bad = { ...probeRun('inspector', 'sonnet', 2), [field]: value }
      threw(check, await runWorkflow({ runs: runs(bad) }), `a run whose ${field} is ${JSON.stringify(value)}`)
    }
  }
}

async function replyWrongType(check) {
  // The reply of a wrong form goes to score as it is, and score gives the run 0 with the cause.
  const runs = [probeRun('inspector', 'opus', 1), probeRun('inspector', 'haiku', 2)]
  const replies = { [runs[0].id]: 'a text, not an object', [runs[1].id]: { findings: [] } }
  const { result, error } = await runWorkflow({ runs }, { reply: run => replies[run.id] })
  check(error === null, `the workflow throws ${error && error.message}`)
  const { byId } = answersById(result)
  for (const run of runs) {
    const entry = (byId[run.id] || [])[0]
    check(entry && same(entry.answer, replies[run.id]),
      `the answer of ${run.id} is ${JSON.stringify(entry && entry.answer)}, not the reply ${JSON.stringify(replies[run.id])}`)
  }
}

async function mixedRoles(check) {
  const runs = ['technician', 'chief-inspector', 'machinist'].map((role, index) => probeRun(role, 'opus', index + 1))
  const { calls, result, error } = await runWorkflow({ runs })
  check(error === null, `the workflow throws ${error && error.message}`)
  for (const run of runs) {
    const call = calls.find(entry => entry.prompt.includes(run.folder))
    check(call && call.agentType === `binc:${run.role}`,
      `${run.id}: the agent type is ${call && call.agentType}, not binc:${run.role}`)
  }
  checkAnswers(check, result, runs)
}

async function manyRuns(check) {
  const runs = Array.from({ length: 20 }, (_, index) => probeRun('inspector', `model${index + 1}`, 1))
  const { calls, result, error } = await runWorkflow({ runs })
  check(error === null, `the workflow throws ${error && error.message}`)
  check(calls.length === 20, `the workflow starts ${calls.length} agents for 20 runs`)
  checkTogether(check, calls)
  checkAnswers(check, result, runs)
}

async function schemaRequired(check) {
  const { calls } = await runWorkflow({ runs: [probeRun('technician', 'opus', 1)] })
  const props = schemaOf(check, calls).properties || {}
  const forms = [
    ['a finding', (props.findings || {}).items, ['file', 'line', 'defect']],
    ['a verdict', (props.verdicts || {}).items, ['id', 'take']],
    ['root_cause', props.root_cause, ['file', 'line']],
  ]
  for (const [what, schema, keys] of forms) {
    const required = (schema && schema.required) || []
    check(keys.every(key => required.includes(key)), `${what} requires ${JSON.stringify(required)}, not ${JSON.stringify(keys)}`)
  }
}

async function promptRules(check) {
  const run = probeRun('toolmaker', 'sonnet', 1)
  const { calls } = await runWorkflow({ runs: [run] })
  const prompt = (calls[0] || {}).prompt || ''
  check(calls.length === 1, `the workflow starts ${calls.length} agents for 1 run`)
  check(/do not look for/i.test(prompt), 'the prompt does not tell the agent not to look for a personnel file')
  check(/no performance report/i.test(prompt), 'the prompt does not tell the agent to write no performance report')
  check(/no file outside/i.test(prompt), 'the prompt does not tell the agent to read no file outside the run folder')
  check(/keys that BRIEF\.md names/.test(prompt), 'the prompt does not tell the agent to return the keys that BRIEF.md names')
  check(/done as true/.test(prompt), 'the prompt does not tell the agent to return done as true')
  check(prompt.includes(`cd "${run.folder}" &&`), `the prompt does not hold the text cd "${run.folder}" &&`)
}

async function logsOfRuns(check) {
  const runs = roleRuns('inspector').slice(0, 4)
  const failed = runs[1]
  const empty = runs[3]
  const stub = { fail: run => run.id === failed.id, none: run => run.id === empty.id }
  const { logs, error } = await runWorkflow({ runs }, stub)
  check(error === null, `the workflow throws ${error && error.message}`)
  const failure = `Probe ${failed.id} failed: stub failure of ${failed.id}`
  check(logs.includes(failure), `the logs ${JSON.stringify(logs)} do not hold "${failure}"`)
  const missing = logs.filter(line => line.startsWith('No answer for: '))
  check(missing.length === 1 && missing[0].includes(`${failed.id}, ${empty.id}`) && !missing[0].includes(runs[0].id),
    `the logs ${JSON.stringify(logs)} do not hold one "No answer for: ${failed.id}, ${empty.id}"`)
}

async function metaWhenToUse(check) {
  const { meta } = await runWorkflow({ runs: [probeRun('inspector', 'opus', 1)] })
  const text = (meta && meta.whenToUse) || ''
  check(text.includes('binc:finance'), `meta.whenToUse ${JSON.stringify(text)} does not name the binc:finance skill`)
  check(/only when the Client says so/.test(text), `meta.whenToUse ${JSON.stringify(text)} does not say only when the Client says so`)
}

// The grep checks of the Green line of Stage 7, on the text of the Finance skill.
async function skillText(check) {
  const text = fs.readFileSync(SKILL, 'utf8')
  const lines = text.split('\n')
  const commands = (text.match(/binc finance probe/g) || []).length
  check(commands >= 4, `SKILL.md names "binc finance probe" ${commands} times, not 4 or more`)
  check(lines.some(line => /probes.as_of/.test(line)), 'SKILL.md does not name probes.as_of')
  check(lines.some(line => line.includes('fourth word')), 'SKILL.md does not say "fourth word"')
}

const CASES = [
  ['args-missing', 'the workflow throws when args.runs is missing', argsMissing],
  ['runs-empty', 'the workflow throws when args.runs is empty', runsEmpty],
  ['runs-wrong-type', 'the workflow throws when args.runs is not a list', runsWrongType],
  ['run-field-missing', 'the workflow throws when a run lacks id, role, model, effort, or folder', runFieldMissing],
  ['agent-per-run', 'one binc:<role> agent with the model, effort, and label of each run', agentPerRun],
  ['prompt', 'the prompt names the run folder, BRIEF.md, cd <folder>, and a probe with no personnel file', promptOfRun],
  ['schema-keys', 'the reply schema is {findings, verdicts, root_cause, done} with only done required', schemaKeys],
  ['schema-forms', 'the reply schema gives the forms that binc finance probe score reads', schemaForms],
  ['answers', 'the workflow returns {runs: [{id, answer}]} with the reply of each run', answersOfRuns],
  ['agent-nothing', 'a run whose agent returns nothing has answer null, and runs once', agentNothing],
  ['agent-throws', 'a run whose agent throws has answer null, and runs once', agentThrows],
  ['parallel', 'the agents of the runs are in flight together', runsTogether],
  ['meta', 'the workflow has meta with a name and a description', metaOfWorkflow],
  ['skill-text', 'the Finance skill passes the grep checks of the Green line', skillText],
  ['run-field-invalid', 'the workflow throws when a run is not an object, or a field is empty or not a text', runFieldInvalid],
  ['reply-wrong-type', 'a reply of a wrong type goes through as the answer', replyWrongType],
  ['mixed-roles', 'one args.runs holds runs of more than one role, each with the agent type of its role', mixedRoles],
  ['many-runs', 'the workflow has no limit on the count of runs: 20 runs all start', manyRuns],
  ['schema-required', 'the items of the reply schema require their keys', schemaRequired],
  ['prompt-rules', 'the prompt gives the rules of a probe and the text cd "<folder>" &&', promptRules],
  ['logs', 'a failed run and the runs with no answer are logged', logsOfRuns],
  ['meta-when', 'meta.whenToUse says that binc:finance starts the workflow only when the Client says so', metaWhenToUse],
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
  const [, , run] = CASES.find(([caseName]) => caseName === name)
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

function caseInWorker(name) {
  return new Promise(resolve => {
    const worker = new Worker(__filename, { workerData: { name } })
    let timer = null
    const finish = problems => {
      clearTimeout(timer)
      worker.terminate()
      resolve(problems)
    }
    timer = setTimeout(() => finish([`the case did not end in ${WORKER_TIMEOUT_MS} ms`]), WORKER_TIMEOUT_MS)
    worker.on('message', finish)
    worker.on('error', error => finish([`the worker throws ${error && error.message}`]))
    worker.on('exit', code => finish([`the worker exits with code ${code} and no result`]))
  })
}

async function main() {
  const failed = []
  for (const [name, behaviour] of CASES) {
    const problems = await caseInWorker(name)
    if (problems.length) failed.push(name)
    for (const problem of problems) console.error(`probes: FAIL ${name} (${behaviour}): ${problem}`)
  }
  if (failed.length) {
    console.error(`probes: selftest failed: ${failed.join(', ')}`)
    process.exitCode = 1
    return
  }
  console.log('probes: selftest passed')
}

if (isMainThread) main()
else caseProblems(workerData.name).then(problems => parentPort.postMessage(problems))
