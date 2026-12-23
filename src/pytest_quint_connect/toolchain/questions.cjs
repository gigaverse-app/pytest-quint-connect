// One model parse, one evaluator per question. Use the same resolution, static
// analysis and state shift as the REPL in the bundled Quint 0.35.0 package.
const fs = require('node:fs')
const path = require('node:path')
const [dist, input, output] = process.argv.slice(2)
const load = name => require(path.join(dist, name))
const { parse, parseExpressionOrDeclaration } = load('parsing/quintParserFrontend')
const { analyzeModules, analyzeInc } = load('quintAnalyzer')
const { Evaluator } = load('runtime/impl/evaluator')
const { newTraceRecorder } = load('runtime/trace')
const { newRng } = load('rng')

const { model, main, queries, seed } = JSON.parse(fs.readFileSync(input, 'utf8'))
const ids = load('idGenerator').newIdGenerator()
const sources = new Map()
const file = load('parsing/sourceResolver').fileSourceResolver(sources)
  .lookupPath(path.dirname(model), path.basename(model))
const body = fs.readFileSync(model, 'utf8')
sources.set(file.toSourceName(), body)
const { modules, table, resolver, errors, sourceMap } = parse(ids, file.toSourceName(), file, body, sources)

function check(errors) {
  if (errors.length) throw Error(errors.map(e => e.message).join('; '))
}
check(errors)
const [problems, analysis] = analyzeModules(table, modules)
check(problems)
resolver.switchToModule(main)

function expression(text) {
  const parsed = parseExpressionOrDeclaration(text, '<question>', ids, sourceMap)
  if (parsed.kind !== 'expr') throw Error('expected one Quint expression')
  load('ir/IRVisitor').walkExpression(resolver, parsed.expr)
  check(resolver.errors.splice(0))
  const id = ids.nextId()
  return { kind: 'def', qualifier: 'action', name: 'q::input' + id, expr: parsed.expr, id }
}

const answers = new Map()
const batch = []
for (const [name, query] of Object.entries(queries)) {
  try {
    batch.push({ name, start: expression(query.setup), probe: expression(query.ask) })
  } catch (error) {
    answers.set(name, { error: error.message })
  }
}

// Static analysis traverses the model's lookup table. Do it once on the
// happy path. Split a bad batch to attribute errors to individual questions.
function evaluate(rows) {
  if (!rows.length) return
  const errors = analyzeInc(analysis, resolver.table, rows.flatMap(r => [r.start, r.probe]))[0]
  if (!errors.length) {
    for (const row of rows) answers.set(row.name, ask(row.start.expr, row.probe.expr))
  } else if (rows.length === 1) {
    answers.set(rows[0].name, { error: errors[0].message })
  } else {
    const mid = Math.floor(rows.length / 2)
    evaluate(rows.slice(0, mid))
    evaluate(rows.slice(mid))
  }
}

// One plain value in ITF, or undefined. A variant without a payload is its name.
function plain({ kind, value, opcode, args }) {
  if (kind === 'int') return { '#bigint': String(value) }
  if (kind === 'bool' || kind === 'str') return value
  if (opcode === 'variant' && args[1].opcode === 'Tup' && !args[1].args.length) return args[0].value
}

function answer(expr) {
  if (expr.opcode !== 'Set' && expr.opcode !== 'List') return plain(expr)
  const items = expr.args.map(plain)
  if (items.includes(undefined)) return
  return expr.opcode === 'Set' ? { '#set': items } : items
}

function ask(start, probe) {
  try {
    const rng = newRng(BigInt(seed))
    const evaluator = new Evaluator(resolver.table, newTraceRecorder(0, rng), rng)
    const ready = evaluator.evaluate(start)
    if (ready.isLeft() && ready.value.code !== 'QNT513') return { error: ready.value.message }
    if (ready.isLeft() || ready.value.value === false) return { error: 'setup refused' }
    if (ready.value.value !== true) return { error: 'setup must be an action or run' }
    evaluator.replShift()
    const result = evaluator.evaluate(probe)
    if (result.isLeft()) return { error: result.value.message }
    const actual = answer(result.value)
    if (actual !== undefined) return { actual }
    return { error: 'ask for yes/no, a number, text, or a set or list of those' }
  } catch (error) {
    return { error: String(error.message) }
  }
}

evaluate(batch)
fs.writeFileSync(output, JSON.stringify(Object.fromEntries(answers)))
