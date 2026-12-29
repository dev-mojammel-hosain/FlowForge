// B15 · cross-language parity for the typed IR.
//
// The Python compiler is the authority. packages/contracts/ir/flowforge-ir-1.json
// holds the canonical bytes and SHA-256 identities it produced; the generated
// TypeScript validator must reproduce them byte for byte, and the structural
// negatives must produce the same leading code as the Python structure checks.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  canonicalJson,
  identitiesOf,
  sha256Hex,
  validateIr,
} from '../packages/contracts/src/ir/flowforge-ir-1.generated.ts'

const vectors = JSON.parse(
  readFileSync(new URL('../packages/contracts/ir/flowforge-ir-1.json', import.meta.url), 'utf8'),
)
const byName = new Map(vectors.vectors.map((vector) => [vector.name, vector]))

test('canonical bytes, decision identity and workflow identity match the Python authority', () => {
  for (const vector of vectors.vectors) {
    const result = identitiesOf(vector.graph)
    assert.equal(result.executable, true, `${vector.name} should validate`)
    assert.equal(result.canonical, vector.canonical, `${vector.name} canonical bytes`)
    assert.equal(sha256Hex(result.canonical), vector.decisionIdentity, `${vector.name} digest of canonical bytes`)
    assert.equal(result.decisionIdentity, vector.decisionIdentity, `${vector.name} decision identity`)
    assert.equal(result.workflowIdentity, vector.workflowIdentity, `${vector.name} workflow identity`)
  }
})

test('reordered nodes match, a label stays outside behaviour, a changed threshold invalidates the decision', () => {
  const invoice = byName.get('invoice')
  const reordered = byName.get('invoice-reordered')
  assert.equal(reordered.canonical, invoice.canonical)
  assert.equal(reordered.decisionIdentity, invoice.decisionIdentity)
  assert.equal(reordered.workflowIdentity, invoice.workflowIdentity)

  const threshold = byName.get('invoice-threshold')
  assert.notEqual(threshold.decisionIdentity, invoice.decisionIdentity)
  assert.notEqual(threshold.canonical, invoice.canonical)

  const renamed = structuredClone(invoice.graph)
  renamed.name = 'Invoice intake (another label)'
  const renamedResult = identitiesOf(renamed)
  assert.equal(renamedResult.executable, true)
  assert.equal(renamedResult.decisionIdentity, invoice.decisionIdentity)
  assert.notEqual(renamedResult.workflowIdentity, invoice.workflowIdentity)
})

test('structural negatives produce the same leading code as the Python structure checks', () => {
  for (const negative of vectors.negatives) {
    const result = validateIr(negative.graph)
    assert.equal(result.executable, false, negative.name)
    for (const code of negative.codes) {
      assert.ok(result.codes.includes(code), `${negative.name}: expected ${code} in ${result.codes.join(',')}`)
    }
  }
})

test('canonicalization refuses floats and integers beyond the safe range', () => {
  assert.throws(() => canonicalJson({ amount_minor: 1.5 }), /floats/)
  assert.throws(() => canonicalJson({ amount_minor: 9007199254740992 }), /unsafe/)
  assert.equal(canonicalJson({ b: 1, a: { d: 2, c: [3, true, null] } }), '{"a":{"c":[3,true,null],"d":2},"b":1}')
})
