import {
  FieldValidationError,
  FormEvaluationSnapshot,
  FormFieldSchema,
  FormSchema,
  FormValues,
} from '../types/domain';
import { evaluateBooleanExpression, evaluateExpression, formulaOrder, formulaRoots, parseExpression } from './astEvaluator';

function isValueEmpty(value: unknown, fieldType: FormFieldSchema['type']): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === 'string') return value.trim() === '';
  if (fieldType === 'multiselect' || fieldType === 'subtable') {
    return !Array.isArray(value) || value.length === 0;
  }
  return false;
}

export function buildInitialFormValues(
  schema: FormSchema,
  seedValues: FormValues = {},
): FormValues {
  const next: FormValues = { ...seedValues };

  for (const field of schema.fields) {
    if (next[field.key] !== undefined) continue;
    if (field.defaultValue !== undefined) {
      next[field.key] = structuredClone(field.defaultValue);
      continue;
    }
    switch (field.type) {
      case 'number':
      case 'currency':
        next[field.key] = 0;
        break;
      case 'multiselect':
      case 'subtable':
        next[field.key] = [];
        break;
      default:
        next[field.key] = '';
    }
  }

  return next;
}

/**
 * Evaluates subtable row computed columns, top-level computedExpr fields (multi-pass for chained formulas),
 * visibleWhen rules, field constraints, and cross-field validation rules.
 */
export function compileForm(schema: FormSchema) {
  const check = (fields: { key: string }[]) => {
    if (fields.length > 200 || new Set(fields.map((f) => f.key)).size !== fields.length ||
        fields.some((f) => !/^[a-z][a-z0-9_]*$/i.test(f.key) || parseExpression(f.key).kind !== 'Identifier'))
      throw new Error('Invalid or duplicate form field keys');
  };
  check(schema.fields);
  const plans = new Map<string, ReturnType<typeof columns>>();
  const deps = new Map<string, Set<string>>();
  function columns(field: FormFieldSchema) {
    const cols = field.columns ?? [];
    check(cols);
    const local = new Set(cols.map((c) => c.key));
    const roots = new Map(cols.map((c) => [c.key, c.computedExpr ? formulaRoots(c.computedExpr, true) : new Set<string>()]));
    for (const root of roots.values()) for (const name of root) if (!local.has(name)) deps.get(field.key)!.add(name);
    return formulaOrder(cols, (c) => roots.get(c.key)!);
  }
  for (const f of schema.fields) {
    deps.set(f.key, f.computedExpr ? formulaRoots(f.computedExpr) : new Set());
    if (f.visibleWhen) parseExpression(f.visibleWhen);
    if (f.type === 'subtable') plans.set(f.key, columns(f));
  }
  for (const rule of schema.crossFieldRules ?? []) parseExpression(rule.conditionExpr);
  return { ordered: formulaOrder(schema.fields, (f) => deps.get(f.key)!), plans };
}

export function evaluateFormSchema(
  schema: FormSchema,
  rawValues: FormValues,
): FormEvaluationSnapshot {
  const values: FormValues = structuredClone(buildInitialFormValues(schema, rawValues));
  const formulaTrace: FormEvaluationSnapshot['formulaTrace'] = {};

  let plan: ReturnType<typeof compileForm>;
  try {
    plan = compileForm(schema);
  } catch (error) {
    return { evaluatedValues: values, visibleMap: {}, formulaTrace, valid: false,
      errors: [{ fieldKey: '', label: schema.title, message: String(error) }] };
  }

  const compute = (key: string, expression: string, scope: FormValues) => {
    try {
      const result = evaluateExpression(expression, scope);
      formulaTrace[key] = { expression, result };
      return result;
    } catch (error) {
      formulaTrace[key] = { expression, result: null, error: String(error) };
      return null;
    }
  };
  for (const field of plan.ordered) {
    if (field.computedExpr) values[field.key] = compute(field.key, field.computedExpr, values);
    const cols = plan.plans.get(field.key);
    const rows = values[field.key];
    if (cols && Array.isArray(rows)) {
      values[field.key] = rows.map((row, rowIndex) => {
        const copy = { ...row };
        for (const col of cols) {
          if (col.computedExpr) copy[col.key] = compute(`${field.key}[${rowIndex}].${col.key}`,
            col.computedExpr, { ...values, ...copy, row: copy, rowIndex });
        }
        return copy;
      });
    }
  }

  // Step 3: Evaluate declarative visibleWhen rules
  const visibleMap: Record<string, boolean> = {};
  for (const field of schema.fields) {
    try {
      visibleMap[field.key] = evaluateBooleanExpression(field.visibleWhen, values, true);
    } catch {
      visibleMap[field.key] = true;
    }
  }

  // Step 4: Validate visible fields & subtable cells
  const errors: FieldValidationError[] = Object.entries(formulaTrace).flatMap(([fieldKey, trace]) =>
    trace.error ? [{ fieldKey, label: fieldKey, message: trace.error }] : []);

  for (const field of schema.fields) {
    if (!visibleMap[field.key]) continue;
    const val = values[field.key];

    if (field.required && isValueEmpty(val, field.type)) {
      errors.push({
        fieldKey: field.key,
        label: field.label,
        message: `「${field.label}」为必填项`,
      });
      continue;
    }

    if (isValueEmpty(val, field.type)) continue;

    if (field.type === 'number' || field.type === 'currency') {
      const numVal = Number(val);
      if (!Number.isFinite(numVal)) {
        errors.push({
          fieldKey: field.key,
          label: field.label,
          message: `「${field.label}」必须是有效数值`,
        });
      } else {
        if (field.min !== undefined && numVal < field.min) {
          errors.push({
            fieldKey: field.key,
            label: field.label,
            message: `「${field.label}」不能小于 ${field.min}`,
          });
        }
        if (field.max !== undefined && numVal > field.max) {
          errors.push({
            fieldKey: field.key,
            label: field.label,
            message: `「${field.label}」不能大于 ${field.max}`,
          });
        }
      }
    }

    if (field.type === 'text' && field.pattern && typeof val === 'string') {
      const regex = new RegExp(field.pattern);
      if (!regex.test(val)) {
        errors.push({
          fieldKey: field.key,
          label: field.label,
          message: `「${field.label}」格式不符合校验规则`,
        });
      }
    }

    if (field.type === 'subtable' && Array.isArray(val) && field.columns) {
      val.forEach((rowObj, idx) => {
        const row = (rowObj ?? {}) as Record<string, unknown>;
        for (const col of field.columns ?? []) {
          const cell = row[col.key];
          if (col.required && (cell === undefined || cell === null || cell === '')) {
            errors.push({
              fieldKey: field.key,
              label: `${field.label} 第${idx + 1}行-${col.label}`,
              rowIndex: idx,
              columnKey: col.key,
              message: `${field.label} 第 ${idx + 1} 行「${col.label}」不能为空`,
            });
            continue;
          }
          if ((col.type === 'number' || col.type === 'currency') && cell !== undefined && cell !== '') {
            const cellNum = Number(cell);
            if (col.min !== undefined && cellNum < col.min) {
              errors.push({
                fieldKey: field.key,
                label: `${field.label} 第${idx + 1}行-${col.label}`,
                rowIndex: idx,
                columnKey: col.key,
                message: `${field.label} 第 ${idx + 1} 行「${col.label}」不能小于 ${col.min}`,
              });
            }
            if (col.max !== undefined && cellNum > col.max) {
              errors.push({
                fieldKey: field.key,
                label: `${field.label} 第${idx + 1}行-${col.label}`,
                rowIndex: idx,
                columnKey: col.key,
                message: `${field.label} 第 ${idx + 1} 行「${col.label}」不能大于 ${col.max}`,
              });
            }
          }
        }
      });
    }
  }

  // Step 5: Cross-field validation rules (conditionExpr must evaluate to true to pass)
  for (const rule of schema.crossFieldRules) {
    try {
      const passed = evaluateBooleanExpression(rule.conditionExpr, values, true);
      if (!passed) {
        errors.push({
          fieldKey: rule.targetFieldKey ?? '__form__',
          label: rule.name,
          message: rule.errorMessage,
        });
      }
    } catch (err) {
      errors.push({
        fieldKey: rule.targetFieldKey ?? '__form__',
        label: rule.name,
        message: `跨字段校验表达式异常: ${err instanceof Error ? err.message : String(err)}`,
      });
    }
  }

  return {
    evaluatedValues: values,
    visibleMap,
    errors,
    valid: errors.length === 0,
    formulaTrace,
  };
}
