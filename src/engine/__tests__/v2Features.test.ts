import { describe, expect, it } from 'vitest';
import { evaluateExpression, parseExpression } from '../astEvaluator';
import { compileForm, evaluateFormSchema } from '../formEngine';
import { returnTargets, verifyWorkflow } from '../workflowVerifier';
import { createDefaultSeedBundle } from '../../data/seedData';

describe('v2 formula and graph tools', () => {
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
