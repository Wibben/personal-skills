#!/usr/bin/env node
// Self-test of skills/design/workflows/design-review.js: the finding_kept pair [kept, found] of each Tech Lead.
// It runs the workflow with an agent of its own, and uses only the modules of node.
// Usage: node design_review_selftest.js

'use strict'

const fs = require('fs')
const path = require('path')

const WORKFLOW = path.join(__dirname, '..', 'skills', 'design', 'workflows', 'design-review.js')
const LEADS = ['the Scheduler', 'the Auditor', 'the Pruner', 'the New Hire']
const failures = []

function finding(problem) {
  return { section: 'Stage 1', quote: problem, problem, fix: `Fix ${problem}`, severity: 'should_fix' }
}

function review(findings) {
  return { findings, report: { did: 'Reviewed the plan.', learned: '', blockers: '' } }
}

function kept(problem, sources, foundBy) {
  const item = { ...finding(problem), found_by: foundBy, evidence: 'The plan text.' }
  if (sources !== undefined) item.sources = sources
  return item
}

// Run the workflow once. reviews maps a lens name to its review, or to null for a lens that
// returns nothing. principal is the reply of the Principal.
async function runWorkflow(reviews, principal) {
  const text = fs.readFileSync(WORKFLOW, 'utf8').replace('export const meta', 'const meta')
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
  const workflow = new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'phase', 'log', text)
  const seen = { principalPrompt: null, principalCalls: 0, schemas: [] }
  const args = {
    repo: '/repo',
    planFile: '/repo/demo_plan.md',
    skillDir: '/skills/staged-plan',
    workers: {
      'tech-lead': LEADS.map((lead, index) => `/state/personnel/design/TECH-LEAD-${index + 1}.md`),
      principal: ['/state/personnel/design/PRINCIPAL-1.md'],
    },
  }
  async function agent(prompt, options) {
    const label = options.label || ''
    seen.schemas.push({ label, schema: options.schema })
    if (label.startsWith('Tech Lead: ')) {
      const value = reviews[label.slice('Tech Lead: '.length)]
      return value === undefined ? null : JSON.parse(JSON.stringify(value))
    }
    if (label === 'The Principal') {
      seen.principalCalls += 1
      seen.principalPrompt = prompt
      return JSON.parse(JSON.stringify(principal))
    }
    throw new Error(`the self-test agent got an unknown label: ${label}`)
  }
  const parallel = fns => Promise.all(fns.map(fn => fn()))
  const pipeline = async () => { throw new Error('the self-test gives no pipeline') }
  const result = await workflow(args, agent, parallel, pipeline, () => {}, () => {})
  return { result, seen }
}

function pairs(result) {
  const out = {}
  for (const entry of result.worker_reports || []) {
    if (entry.role === 'tech-lead') out[entry.label.slice('Tech Lead: '.length)] = entry.metrics.finding_kept
  }
  return out
}

function check(name, condition, detail) {
  if (!condition) failures.push(`${name}: ${detail}`)
}

// Assert the pair of each lens in expected, and that kept is never greater than found.
function checkPairs(name, result, expected) {
  const given = pairs(result)
  for (const [lead, pair] of Object.entries(expected)) {
    check(name, JSON.stringify(given[lead]) === JSON.stringify(pair),
      `${lead}: the workflow gives ${JSON.stringify(given[lead])}, the case expects ${JSON.stringify(pair)}`)
  }
  for (const [lead, pair] of Object.entries(given)) {
    check(name, Array.isArray(pair) && pair[0] <= pair[1],
      `${lead}: the workflow gives ${JSON.stringify(pair)}, with kept greater than found`)
  }
}

function checkIds(name, seen, present, absent) {
  const prompt = seen.principalPrompt || ''
  for (const id of present) {
    check(name, prompt.includes(`"id": "${id}"`), `the prompt of the Principal does not hold "id": "${id}"`)
  }
  for (const id of absent) {
    check(name, !prompt.includes(`"id": "${id}"`), `the prompt of the Principal holds the Tech Lead's own "id": "${id}"`)
  }
}

async function case1() {
  // The Scheduler returns two findings, and each other lens returns one.
  const reviews = {
    'the Scheduler': review([finding('s1'), finding('s2')]),
    'the Auditor': review([finding('a1')]),
    'the Pruner': review([finding('p1')]),
    'the New Hire': review([finding('n1')]),
  }
  const principal = {
    findings: [
      kept('A', ['1.1', '4.1'], ['the Scheduler', 'the New Hire']),
      kept('B', ['4.1', '9.9'], ['the New Hire']),
      kept('C', ['2.1'], ['the Auditor', 'the New Hire']),
    ],
    rejected: [
      { problem: 's2', found_by: 'the Scheduler', why: 'The plan states it.' },
      { problem: 'p1', found_by: 'the Pruner', why: 'The goal needs it.' },
    ],
    report: { did: 'Confirmed the findings.', learned: '', blockers: '' },
  }
  const { result, seen } = await runWorkflow(reviews, principal)
  checkPairs('case 1', result, { 'the Scheduler': [1, 2], 'the Auditor': [1, 1], 'the Pruner': [0, 1], 'the New Hire': [1, 1] })
  checkIds('case 1', seen, ['1.1', '1.2', '2.1', '3.1', '4.1'], [])
  check('case 1', (result.findings || []).length === 3 && result.plan_blocking === 0,
    `the result does not keep the 3 findings of the Principal with plan_blocking 0: ${JSON.stringify(result.findings)}`)
}

async function case2() {
  // The Scheduler returns two findings, and each other lens returns none.
  const reviews = {
    'the Scheduler': review([finding('s1'), finding('s2')]),
    'the Auditor': review([]),
    'the Pruner': review([]),
    'the New Hire': review([]),
  }
  const principal = {
    findings: [kept('A', ['1.1', '1.2'], ['the Scheduler'])],
    rejected: [],
    report: { did: 'Merged two findings.', learned: '', blockers: '' },
  }
  const { result, seen } = await runWorkflow(reviews, principal)
  checkPairs('case 2', result, { 'the Scheduler': [2, 2], 'the Auditor': [0, 0], 'the Pruner': [0, 0], 'the New Hire': [0, 0] })
  checkIds('case 2', seen, ['1.1', '1.2'], [])
}

async function case3() {
  // Each lens returns no finding, so the Principal does not run.
  const reviews = Object.fromEntries(LEADS.map(lead => [lead, review([])]))
  const { result, seen } = await runWorkflow(reviews, { findings: [], rejected: [], report: null })
  check('case 3', seen.principalCalls === 0, `the Principal ran ${seen.principalCalls} times with no finding`)
  checkPairs('case 3', result, Object.fromEntries(LEADS.map(lead => [lead, [0, 0]])))
}

async function case4() {
  // The Auditor returns nothing, a kept finding has no sources, and a Tech Lead gives its own id.
  const reviews = {
    'the Scheduler': review([finding('s1')]),
    'the Auditor': null,
    'the Pruner': review([finding('p1')]),
    'the New Hire': review([{ ...finding('n1'), id: '7.7' }]),
  }
  const principal = {
    findings: [
      kept('E', undefined, ['the Scheduler']),
      kept('F', ['3.1'], ['the Pruner']),
    ],
    rejected: [{ problem: 'n1', found_by: 'the New Hire', why: 'The plan states it.' }],
    report: { did: 'Confirmed two findings.', learned: '', blockers: '' },
  }
  const { result, seen } = await runWorkflow(reviews, principal)
  checkPairs('case 4', result, { 'the Scheduler': [0, 1], 'the Pruner': [1, 1], 'the New Hire': [0, 1] })
  check('case 4', !('the Auditor' in pairs(result)), 'the Auditor, which returned nothing, has a pair')
  check('case 4', JSON.stringify(result.missing_reviews) === JSON.stringify(['the Auditor']),
    `missing_reviews is ${JSON.stringify(result.missing_reviews)}, not ["the Auditor"]`)
  checkIds('case 4', seen, ['1.1', '3.1', '4.1'], ['7.7', '2.1'])
}

// The severity list in the schema of a call: the enum of findings[].severity, or undefined.
function severities(schema) {
  const severity = (((((schema || {}).properties || {}).findings || {}).items || {}).properties || {}).severity
  return severity && severity.enum
}

// Assert that each call whose label passes the filter has the severity list blocking and should_fix only.
function checkSeverities(name, seen, who, filter) {
  const calls = seen.schemas.filter(call => filter(call.label))
  check(name, calls.length > 0, `no call of ${who} ran`)
  for (const call of calls) {
    const given = severities(call.schema)
    const sorted = Array.isArray(given) ? [...given].sort() : given
    check(name, JSON.stringify(sorted) === JSON.stringify(['blocking', 'should_fix']),
      `${call.label}: the severity list of its schema is ${JSON.stringify(given)}, the case expects ["blocking","should_fix"] with no nit`)
  }
}

// Two lenses return a finding each, so the Principal runs. It keeps one and rejects the other as a nit.
async function runNitReview() {
  const reviews = {
    'the Scheduler': review([finding('s1')]),
    'the Auditor': review([finding('a1')]),
    'the Pruner': review([]),
    'the New Hire': review([]),
  }
  const principal = {
    findings: [kept('G', ['1.1'], ['the Scheduler'])],
    rejected: [{ problem: 'a1', found_by: 'the Auditor', why: 'nit' }],
    report: { did: 'Confirmed one finding.', learned: '', blockers: '' },
  }
  return (await runWorkflow(reviews, principal)).seen
}

async function case5() {
  // A Tech Lead cannot report a nit: the severity list of each Tech Lead schema is blocking and should_fix.
  checkSeverities('case 5', await runNitReview(), 'a Tech Lead', label => label.startsWith('Tech Lead: '))
}

async function case6() {
  // The Principal cannot keep a nit: the severity list of the Principal schema is blocking and should_fix.
  checkSeverities('case 6', await runNitReview(), 'the Principal', label => label === 'The Principal')
}

async function main() {
  for (const run of [case1, case2, case3, case4, case5, case6]) {
    try {
      await run()
    } catch (error) {
      failures.push(`${run.name}: the workflow throws ${error && error.stack ? error.stack.split('\n')[0] : error}`)
    }
  }
  if (failures.length) {
    for (const line of failures) console.error(`design_review: FAIL ${line}`)
    console.error(`design_review: selftest failed: ${failures.length} failures`)
    process.exit(1)
  }
  console.log('design_review: selftest passed')
}

main()
