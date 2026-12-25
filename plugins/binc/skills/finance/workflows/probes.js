export const meta = {
  name: 'finance-probes',
  description: 'binc Finance role probes: each prepared probe run is one agent of its role, with the model and the effort of the run',
  whenToUse: 'Started by the binc:finance skill, only when the Client says so. Do not start it by hand.',
  phases: [{ title: 'Probe', detail: 'one agent for each run of args.runs, all in parallel' }],
}

const FIELDS = ['id', 'role', 'model', 'effort', 'folder']

// score reads findings, verdicts, and root_cause. Each role brief names the keys that its role returns, and done is one of them.
const REPLY = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      description: 'Inspector: one finding for each fault',
      items: {
        type: 'object',
        properties: { file: { type: 'string' }, line: { type: 'integer' }, defect: { type: 'string' } },
        required: ['file', 'line', 'defect'],
      },
    },
    verdicts: {
      type: 'array',
      description: 'Chief Inspector: one verdict for each edit',
      items: {
        type: 'object',
        properties: { id: { type: 'string' }, take: { type: 'boolean' } },
        required: ['id', 'take'],
      },
    },
    root_cause: {
      type: 'object',
      description: 'Technician: the line of the root cause',
      properties: { file: { type: 'string' }, line: { type: 'integer' } },
      required: ['file', 'line'],
    },
    done: { type: 'boolean', description: 'true when you finished the task of BRIEF.md' },
  },
  required: ['done'],
}

if (!args || !Array.isArray(args.runs) || !args.runs.length) {
  throw new Error('finance-probes needs args.runs: a non-empty list of {id, role, model, effort, folder}, the entries of runs in runs.json.')
}
args.runs.forEach((run, index) => {
  const missing = run && typeof run === 'object' ? FIELDS.filter(field => typeof run[field] !== 'string' || !run[field]) : FIELDS
  if (missing.length) throw new Error(`Run ${index + 1} of args.runs has no text for: ${missing.join(', ')}.`)
})

function prompt(run) {
  return `This task is a probe of the binc role ${run.role}. A probe has no personnel file: do not look for one, and write no performance report.

Your run folder is ${run.folder}. Read ${run.folder}/BRIEF.md first, and do the task that it gives.
- Work only in the run folder. Read no file outside it.
- Start each Bash command with this text: cd "${run.folder}" &&
- Return the keys that BRIEF.md names, and done as true.`
}

// A run that fails gets the answer null. It does not run again as another agent type, so its cost stays on its role.
async function probe(run) {
  try {
    const reply = await agent(prompt(run), {
      agentType: `binc:${run.role}`, model: run.model, effort: run.effort, label: `Probe: ${run.id}`, phase: 'Probe', schema: REPLY,
    })
    return reply || null
  } catch (error) {
    log(`Probe ${run.id} failed: ${error.message}`)
    return null
  }
}

phase('Probe')
const answers = await parallel(args.runs.map(run => () => probe(run)))
const missing = args.runs.filter((run, index) => !answers[index]).map(run => run.id)
if (missing.length) log(`No answer for: ${missing.join(', ')}.`)

return { runs: args.runs.map((run, index) => ({ id: run.id, answer: answers[index] })) }
