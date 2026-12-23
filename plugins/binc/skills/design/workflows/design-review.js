export const meta = {
  name: 'design-review',
  description: 'The binc design crew reviews a plan: four Tech Leads, each through one lens, then the Principal confirms and merges their findings',
  whenToUse: 'Started by the binc:design skill, which passes the args. Do not start it by hand.',
  phases: [
    { title: 'Review', detail: 'the Scheduler, the Auditor, the Pruner, and the New Hire' },
    { title: 'Confirm', detail: 'the Principal checks each finding and removes duplicates' },
  ],
}

const LENSES = [
  {
    name: 'the Scheduler',
    lens: `order and preconditions. Look for:
- a stage that depends on a later stage, or on work that no stage does
- a precondition that a stage needs and its Additional context does not state
- stages in the wrong order: groundwork and refactors go before the features that need them
- a step that cannot run before an earlier step in the same stage
- an entry point or a caller of a changed function that no stage converts, or that a stage breaks until a later stage
- a shared block or a base type that carries a field that most of its users do not have
- a Depends on: line that leaves out a stage whose result the stage uses
- two stages that run at the same time and change one file or one interface
- a tiger team with no sync stage`,
  },
  {
    name: 'the Auditor',
    lens: `verification. Look for:
- a Green: line that a reader cannot check, or that a test which did no work would also pass
- a Green: line with no matching row in the verification table, or a row with no stage
- a run that repeats N times where nothing checks that the count equals N
- a check pattern that does not match the output that the plan says the code prints
- a stage that does not keep the tests in "What passes today" passing
- a stage that removes duplicates with no Green line that counts the copies left`,
  },
  {
    name: 'the Pruner',
    lens: `scope, simplicity, and test economy. Ask of every stage, step, and design point: does the goal need it? Look for:
- a stage, step, option, or abstraction that the work items do not ask for
- new code where the plan's "What to build on" or the repository already has a helper
- a design that is more complex than the goal needs
- text that records how the plan changed, rejected options, or "Decision" labels
- a reason given more than once, or a "do not" with no real temptation behind it
- an Extension point bullet with a future use that names no source: a ticket, the Client's words, or code that already repeats the shape
- a requirement to keep an incidental property of the old code, such as option order or exact output text, with no consumer named for it
- a test case that pins text, wording, a constant, or a word count of a doc
- two cases, or a case and a Green clause, that check one behaviour
- a new test file or a new helper, where a case that exists can take the check
- a Green clause that greps a doc for a phrase, where QC reads the diff
- a check that runs a tool on files that the stage does not change
A structure that an Extension point bullet names, with a source for each use, is not over-engineering. Do not report it as one.
Keep each test that protects real behaviour, and each rule of the Client. Do not report them.`,
  },
  {
    name: 'the New Hire',
    lens: `a cold start. You are on your first day, with only the plan and the repository. Look for:
- a file, function, type, field, route, or config key that does not exist and that no stage creates
- a stage summary that makes sense only with its Additional context
- two sections that contradict each other
- a term that the plan uses before it defines it, or uses for two things
- a step that names no file, function, or command to act on`,
  },
]

const REPORT = {
  type: 'object',
  description: 'Your performance report, as policy.md defines it',
  properties: {
    did: { type: 'string', description: 'What you found, in one or two lines' },
    learned: { type: 'string', description: 'What the next worker in your role should know' },
    blockers: { type: 'string', description: 'What stopped you or slowed you down. Empty if nothing' },
    facts: {
      type: 'array',
      description: 'Facts about the project that stay true, each with its source. Empty if none',
      items: { type: 'object', properties: { claim: { type: 'string' }, source: { type: 'object', properties: { ref: { type: 'string' } }, required: ['ref'] } }, required: ['claim', 'source'] },
    },
  },
  required: ['did', 'learned', 'blockers'],
}
const FINDING_ITEM = {
  type: 'object',
  properties: {
    section: { type: 'string', description: 'The section or stage heading' },
    quote: { type: 'string', description: 'The exact plan text that has the problem, if any' },
    problem: { type: 'string' },
    fix: { type: 'string', description: 'The change to the plan that fixes it' },
    severity: { type: 'string', enum: ['blocking', 'should_fix'] },
  },
  required: ['section', 'problem', 'fix', 'severity'],
}
const REVIEW = {
  type: 'object',
  properties: { findings: { type: 'array', items: FINDING_ITEM }, report: REPORT },
  required: ['findings', 'report'],
}
const CONFIRMED = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          ...FINDING_ITEM.properties,
          found_by: { type: 'array', items: { type: 'string' } },
          sources: { type: 'array', items: { type: 'string' }, description: 'The id of each finding that you merged into this one' },
          evidence: { type: 'string', description: 'What in the plan or the repository confirms it' },
        },
        required: [...FINDING_ITEM.required, 'found_by', 'sources', 'evidence'],
      },
    },
    rejected: {
      type: 'array',
      items: {
        type: 'object',
        properties: { problem: { type: 'string' }, found_by: { type: 'string' }, why: { type: 'string' } },
        required: ['problem', 'found_by', 'why'],
      },
    },
    report: REPORT,
  },
  required: ['findings', 'rejected', 'report'],
}

if (!args || !args.repo || !args.planFile || !args.skillDir || !args.workers) {
  throw new Error('design-review needs args: repo, planFile, skillDir, workers. Optional: models, built.')
}
// args.workers: {role: [personnel file path, ...]}, staffed by binc HR before the review.
const planned = { 'tech-lead': LENSES.length, principal: 1 }
for (const [role, count] of Object.entries(planned)) {
  const staffed = (args.workers[role] || []).length
  if (staffed !== count) throw new Error(`args.workers.${role} must list ${count} workers for this review, got ${staffed}.`)
}
const techLeads = args.workers['tech-lead']
const principal = args.workers.principal[0]
const models = args.models || {}

// The id of a finding: the lens number and the finding number, each from 1. So 4.2 is the second finding of the New Hire.
function findingId(lensIndex, findingIndex) {
  return `${lensIndex + 1}.${findingIndex + 1}`
}

// The count of the ids that are in the sources of one or more kept findings. So it is never more than ids.length.
function keptCount(ids, kept) {
  const sources = new Set(kept.flatMap(finding => finding.sources || []))
  return ids.filter(id => sources.has(id)).length
}

function workerBrief(worker) {
  return `Your personnel file is ${worker}. Read it first. End with your performance report in the report field.\n\n`
}

// Run one call as the role's binc agent. A retry as a default agent keeps the same worker and prompt.
async function runAs(role, prompt, options) {
  const assigned = { ...options, ...(models[role] || {}) }
  try {
    const result = await agent(prompt, { ...assigned, agentType: `binc:${role}` })
    if (result) return result
  } catch (error) {
    log(`Agent type binc:${role} failed (${error.message}). ${options.label} runs as a default agent.`)
  }
  return agent(prompt, assigned)
}

const BUILT = args.built ? ` Some stages are built already, committed or not: ${args.built}. Review the stages that are not built, and check each count and each sentence on the current code against the built code.` : ''
const CONTEXT = `The plan is ${args.planFile}, for the repository ${args.repo}. The plan should follow the shape in ${args.skillDir}/templates/plan.md and the rules in ${args.skillDir}/references/conventions.md. Read the plan in full, and read the code that it names.${BUILT}`

function reviewPrompt(lead, worker) {
  return `${workerBrief(worker)}You are ${lead.name}, a Tech Lead on the design crew. You review the stages of a plan that are not built yet. You are read-only: do not change any file.

${CONTEXT}

Your lens is ${lead.lens}

Report only problems in your lens. Other Tech Leads cover the rest. For each problem, quote the plan text, say what is wrong, and give the fix. Severity: blocking (the Machinist cannot build the plan correctly), or should_fix (the plan works but misleads or wastes work). Do not report a nit: a problem that changes neither what the Machinist builds nor what a reader understands. Report nothing you cannot point at in the plan or the code.`
}

phase('Review')
// The Principal needs every review at once to remove duplicates, so this is a barrier.
const reviews = await parallel(LENSES.map((lead, index) => () =>
  runAs('tech-lead', reviewPrompt(lead, techLeads[index]), { label: `Tech Lead: ${lead.name}`, phase: 'Review', schema: REVIEW })))
const missing = LENSES.filter((lead, index) => !reviews[index]).map(lead => lead.name)
if (missing.length) log(`No review from: ${missing.join(', ')}.`)
const all = LENSES.flatMap((lead, index) => (reviews[index] ? reviews[index].findings.map((finding, number) => ({ found_by: lead.name, ...finding, id: findingId(index, number) })) : []))

phase('Confirm')
let confirmed = { findings: [], rejected: [], report: null }
if (all.length) {
  const principalPrompt = `${workerBrief(principal)}You are the Principal of the design crew. Four Tech Leads reviewed a plan. Confirm their findings before the Architect acts on them. You are read-only: do not change any file.

${CONTEXT}

For each finding below:
1. Check it against the plan text and the code. Keep it only if you can confirm it, and say what confirms it.
2. Merge findings that describe the same problem, and list every Tech Lead who found it. In sources, give the id of each finding that you merged into it. Give each id in one kept finding at most.
3. Correct the severity if it is wrong. Put a finding that is only a nit in rejected, with the reason nit. A nit changes neither what the Machinist builds nor what a reader understands.
Put every finding that you cannot confirm in rejected, with the reason. Order the kept findings: blocking first, then should_fix.

The findings, as JSON:
${JSON.stringify(all, null, 1)}`
  confirmed = await runAs('principal', principalPrompt, { label: 'The Principal', phase: 'Confirm', schema: CONFIRMED })
  if (!confirmed) throw new Error('The Principal returned nothing. The raw findings are in the workflow journal.')
}

// One performance report for each planned worker that ran, with the metrics that HR needs.
const workerReports = LENSES.map((lead, index) => reviews[index] && {
  role: 'tech-lead', worker: techLeads[index], label: `Tech Lead: ${lead.name}`, report: reviews[index].report,
  metrics: { finding_kept: [keptCount(reviews[index].findings.map((finding, number) => findingId(index, number)), confirmed.findings), reviews[index].findings.length] },
}).filter(Boolean)
if (confirmed.report) {
  workerReports.push({ role: 'principal', worker: principal, label: 'The Principal', report: confirmed.report, metrics: {} })
}
const { report, ...result } = confirmed
return {
  ...result,
  missing_reviews: missing,
  plan_blocking: confirmed.findings.filter(finding => finding.severity === 'blocking').length,
  worker_reports: workerReports,
  workers_not_run: [...techLeads.filter((worker, index) => !reviews[index]), ...(all.length && !confirmed.report ? [principal] : [])],
}
