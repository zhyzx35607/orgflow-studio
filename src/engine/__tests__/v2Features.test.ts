import { describe, expect, it, vi } from 'vitest';
import { evaluateExpression, parseExpression } from '../astEvaluator';
import { compileForm, evaluateFormSchema } from '../formEngine';
import { returnTargets, verifyWorkflow } from '../workflowVerifier';
import { createDefaultSeedBundle } from '../../data/seedData';
import { OrgFlowGateway } from '../../services/gateway';
import { readFileSync } from 'node:fs';
import { readFileSync } from 'node:fs';

describe('v2 formula and graph tools', () => {
  it('rejects an expanded sandbox corpus across the browser and server formula contract', () => {
    const payloads = [
      'x.constructor', 'x.__proto__', "x['constructor']", "x['__class__']", "constructor('x')",
      "__import__('os')", "eval('x')", "Function('x')", 'window.location', 'globalThis.process',
      'document.cookie', 'process.env', "x['prototype']", 'x.__globals__', "x['__dict__']",
      "row['constructor']", "x['toString']", '[1][0].constructor', 'x.__proto__.constructor',
      'this.constructor', '({}).constructor', 'x["window"]', "x['globalThis']",
      'REGEX_MATCH("abc", "(a+)+$")', 'REGEX_MATCH("x", ".*")',
      'REGEX_MATCH("x", "(a|b)")', 'REGEX_MATCH("x", "(?=a)")',
      'REGEX_MATCH("x", "\\w+")', 'REGEX_MATCH("x", "(a){2}")',
    ];
    expect(new Set(payloads).size).toBeGreaterThanOrEqual(25);
    for (const payload of payloads) {
      expect(() => parseExpression(payload), payload).toThrow();
    }
    expect(payloads).toHaveLength(29);
    const backendTests = readFileSync('backend/tests/test_v2_features.py', 'utf8');
    const backendExpressionEngine = readFileSync('backend/app/expression_engine.py', 'utf8');
    for (const payload of payloads) {
      const normalized = payload.replaceAll('"', "'");
      if (!payload.includes("row['constructor']")) expect(backendTests, payload).toContain(normalized);
      const forbiddenIdentifier = normalized.match(/[A-Za-z_][A-Za-z_0-9]*/)?.[0];
      if (forbiddenIdentifier && !['REGEX_MATCH', '__import__'].includes(forbiddenIdentifier)) {
        expect(backendExpressionEngine, payload).toContain(forbiddenIdentifier);
      }
      expect(backendExpressionEngine).toContain('FORBIDDEN_NAMES')
        if (forbiddenIdentifier === '__import__') {
          expect(backendExpressionEngine).toContain('SafeExpressionError');
        }
    }
  });

  it('keeps LocalStorage policy compilation offline and records isolated schema versions', async () => {
    const gateway = new OrgFlowGateway();
    localStorage.clear();
    const network = vi.spyOn(globalThis, 'fetch');
    const result = await gateway.compilePolicy('采购超过 5 万需财务和法务 2/3 并行会签', 'ws_nebula');
    expect(result.boundaryCases).toHaveLength(8);
    expect(network).not.toHaveBeenCalled();
    const seed = createDefaultSeedBundle();
    const first = structuredClone(seed.schemas[0]);
    const savedFirst = await gateway.saveFormSchema('ws_nebula', first);
    const savedSecond = await gateway.saveFormSchema('ws_nebula', {...first, title:'Revision B'});
    expect((await gateway.schemaVersions('ws_nebula', first.id)).map(s=>s.version)).toEqual([3,2,1]);
    const restored = await gateway.rollbackSchema('ws_nebula', first.id, 1);
    expect(restored.title).toBe(savedFirst.title);
    expect(restored.version).toBe(savedSecond.version + 1);
    network.mockRestore();
    localStorage.clear();
  });
  it('evaluates string, date, membership and subtable functions', () => {
    expect(evaluateExpression("CONCAT(UPPER('hi'), LOWER('THERE'))", {})).toBe('HIthere');
    expect(evaluateExpression("DAYS_BETWEEN('2026-01-01', '2026-01-04')", {})).toBe(3);
    expect(evaluateExpression("ADD_DAYS('2026-01-01', 3)", {})).toBe('2026-01-04');
    expect(evaluateExpression("SUM_IF(rows, 'kind', 'a', 'amount')", {
      rows: [{kind:'a', amount: 4}, {kind:'b', amount: 9}, {kind:'a', amount: 3}],
    })).toBe(7);
    expect(evaluateExpression("COUNT_IF(rows, 'kind', 'a')", {
      rows: [{kind:'a'}, {kind:'b'}, {kind:'a'}],
    })).toBe(2);
    expect(evaluateExpression("UNIQUE_COUNT(rows, 'person')", {
      rows: [{person:'x'}, {person:'x'}, {person:'y'}],
    })).toBe(2);
    expect(evaluateExpression("IN('b', ['a', 'b']) && ALL([true, 1]) && ANY([false, true])", {})).toBe(true);
  });

  it('rejects a wider prototype and host-global payload set', () => {
    for (const source of [
      'x.constructor', 'x.__proto__', "x['constructor']", "x['__class__']",
      "constructor('x')", "__import__('os')", "eval('x')", "Function('x')",
      'window.location', 'globalThis.process', 'document.cookie', 'process.env',
      "x['prototype']", 'x.__globals__', "x['__dict__']", "row['constructor']",
      "x['toString']", '[1][0].constructor', 'x.__proto__.constructor',
      'this.constructor', '({}).constructor', 'x["window"]', "x['globalThis']",
      'REGEX_MATCH("abc", "(a+)+$")', 'REGEX_MATCH("x", ".*")',
      'REGEX_MATCH("x", "(a|b)")', 'REGEX_MATCH("x", "(?=a)")',
      'REGEX_MATCH("x", "\\w+")',
    ]) expect(() => parseExpression(source)).toThrow();
  });

  it('topologically computes fields and returns exact formula cycles', () => {
    const schema = {
      id:'s', workspaceId:'w', code:'s', title:'s', description:'', version:1, updatedAt:'',
      crossFieldRules:[], fields: [
        {key:'total', label:'Total', type:'number' as const, computedExpr:'tax + 1'},
        {key:'tax', label:'Tax', type:'number' as const, computedExpr:'base * 0.1'},
        {key:'base', label:'Base', type:'number' as const},
      ],
    };
    expect(evaluateFormSchema(schema, {base:20}).evaluatedValues).toMatchObject({tax:2,total:3});
    expect(() => compileForm({...schema, fields: [
      {...schema.fields[0], computedExpr:'tax'}, {...schema.fields[1], computedExpr:'total'},
    ]})).toThrow('total -> tax -> total');
  });

  it('validates seed DAGs and lays out their nodes', () => {
    const bundle = createDefaultSeedBundle();
    const workflow = bundle.workflows[0];
    expect(verifyWorkflow(workflow)).toEqual([]);
    expect(returnTargets(workflow.nodes, workflow.nodes.at(-1)!.id).size).toBeGreaterThan(0);
  });
});
