import { FIELD_META, hasOptions, isStatic, newField, fieldPage } from './formConfig.js';

export function moveField(schema, sourceId, targetId, pageCount) {
  if (sourceId === targetId) return schema;
  const source = schema.find(f => f.id === sourceId);
  const target = schema.find(f => f.id === targetId);
  if (!source || !target) return schema;
  const next = schema.filter(f => f.id !== sourceId);
  const targetIndex = next.findIndex(f => f.id === targetId);
  next.splice(targetIndex, 0, { ...source, page: fieldPage(target, pageCount) });
  return next;
}

export function moveFieldByOne(schema, fieldId, direction, pageCount) {
  const current = schema.find(f => f.id === fieldId);
  if (!current) return schema;
  const siblings = schema.filter(f => fieldPage(f, pageCount) === fieldPage(current, pageCount));
  const position = siblings.findIndex(f => f.id === fieldId);
  const neighbor = siblings[position + direction];
  if (!neighbor) return schema;
  const next = [...schema];
  const a = next.findIndex(f => f.id === fieldId);
  const b = next.findIndex(f => f.id === neighbor.id);
  [next[a], next[b]] = [next[b], next[a]];
  return next;
}

export function changeFieldType(field, type) {
  if (!FIELD_META[type] || type === field.type) return field;
  const defaults = newField(type);
  const next = {
    id: field.id,
    type,
    label: field.label,
    help: field.help || '',
    required: isStatic(type) ? false : Boolean(field.required),
    page: field.page || 0,
  };
  if (hasOptions(type)) next.options = hasOptions(field.type) ? [...(field.options || [])] : defaults.options;
  if (type === 'rating') next.scale = field.type === 'rating' ? (field.scale || 5) : 5;
  if (type === 'email') next.send_receipt = field.type === 'email' ? field.send_receipt !== false : true;
  return next;
}
