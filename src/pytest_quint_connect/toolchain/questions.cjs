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
  const definition = { kind: 'def', qualifier: 'action', name: 'q::input', expr: parsed.expr, id: ids.nextId() }
  check(analyzeInc(analysis, resolver.table, [definition])[0])
  return parsed.expr
}

function ask({ setup, ask }) {
  try {
    const start = expression(setup)
    const probe = expression(ask)
    const rng = newRng(BigInt(seed))
    const evaluator = new Evaluator(resolver.table, newTraceRecorder(0, rng), rng)
    const ready = evaluator.evaluate(start)
    if (ready.isLeft() && ready.value.code !== 'QNT513') return { error: ready.value.message }
    if (ready.isLeft() || ready.value.value === false) return { error: 'setup refused' }
    if (ready.value.value !== true) return { error: 'setup must be an action or run' }
    evaluator.replShift()
    const result = evaluator.evaluate(probe)
    if (result.isLeft()) return { error: result.value.message }
    const { kind, value } = result.value
    if (kind === 'int') return { actual: { '#bigint': String(value) } }
    if (kind === 'bool' || kind === 'str') return { actual: value }
    return { error: 'expected a Boolean, integer or string' }
  } catch (error) {
    return { error: String(error.message) }
  }
}

const answers = Object.entries(queries).map(([name, query]) => [name, ask(query)])
fs.writeFileSync(output, JSON.stringify(Object.fromEntries(answers)))

