// The loader, the stubs, and the runner that the self-tests of the Workflow scripts share.
// It uses only the modules of node.

'use strict'

const fs = require('fs')
const { Worker, isMainThread, parentPort, workerData } = require('worker_threads')

const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor

// Read the Workflow script file, and return it as an AsyncFunction of args, agent, parallel, pipeline, phase, log,
// and captured. When captured is an object, it gets the meta of the script at the end, also when the script throws.
function loadWorkflow(file) {
  const text = fs.readFileSync(file, 'utf8').replace('export const meta', 'var meta')
  const body = `try {\n${text}\n} finally {\n` +
    "  if (captured) captured.meta = typeof meta === 'undefined' ? undefined : meta\n}"
  return new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'phase', 'log', 'captured', body)
}

// Run the thunks together. A thunk that throws gives null, and the call never rejects, as in the Workflow tool.
function stubParallel(thunks) {
  return Promise.all(thunks.map(thunk => (async () => thunk())().catch(() => null)))
}

// Run the stages on each item, each item on its own. An item whose stage throws gives null.
function stubPipeline(items, ...stages) {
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

function withTimeout(promise, ms) {
  let timer
  const limit = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`the case did not end in ${ms} ms`)), ms)
  })
  return Promise.race([promise, limit]).finally(() => clearTimeout(timer))
}

// Run the case with this name in this thread, and return its problems.
async function caseProblems(cases, name, caseMs) {
  const entry = cases.find(([caseName]) => caseName === name)
  const run = entry[entry.length - 1]
  const problems = []
  const check = (condition, detail) => {
    if (!condition) problems.push(detail)
  }
  try {
    const returned = await withTimeout(Promise.resolve(run(check)), caseMs)
    if (Array.isArray(returned)) problems.push(...returned)
  } catch (error) {
    problems.push(`the case throws ${error && error.stack ? error.stack.split('\n')[0] : error}`)
  }
  return problems
}

// Run the case with this name in a worker thread of file, and return its problems. A wrong build can loop on
// promises that are already settled. That loop blocks each timer of its thread, so the timer of this thread stops
// the worker.
function caseInWorker(file, name, workerMs) {
  return new Promise(resolve => {
    const worker = new Worker(file, { workerData: { name } })
    let timer = null
    const finish = problems => {
      clearTimeout(timer)
      worker.terminate()
      resolve(problems)
    }
    timer = setTimeout(() => finish([`the case did not end in ${workerMs} ms, and its own time limit did not stop it`]),
      workerMs)
    worker.on('message', finish)
    worker.on('error', error => finish([`the worker throws ${error && error.message}`]))
    worker.on('exit', code => finish([`the worker exits with code ${code} and no result`]))
  })
}

// Run each case of the self-test file. A case entry is a list with the name first and the function last. The
// function gets check(condition, detail), and it can also return a list of problem texts.
// In the main thread, start one worker of file for each case, in order, print each problem, and print the verdict
// with the exit code 1 on a failure. In a worker thread, run the case of workerData.name with the limit caseMs.
async function runCases(file, prefix, cases, { caseMs, workerMs }) {
  if (!isMainThread) {
    parentPort.postMessage(await caseProblems(cases, workerData.name, caseMs))
    return
  }
  const failed = []
  for (const [name] of cases) {
    const problems = await caseInWorker(file, name, workerMs)
    if (problems.length) failed.push(name)
    for (const problem of problems) console.error(`${prefix}: FAIL ${name}: ${problem}`)
  }
  if (failed.length) {
    console.error(`${prefix}: selftest failed: ${failed.join(', ')}`)
    process.exitCode = 1
    return
  }
  console.log(`${prefix}: selftest passed`)
}

module.exports = { loadWorkflow, stubParallel, stubPipeline, runCases }
