export function suggestedQuestions(mappings = []) {
  const first = mappings[0];
  if (!first) return [];
  const label = (mapping) => mapping.label || mapping.entity;
  const questions = [`列出 ${label(first)} 的資料。`];
  const field = Object.entries(first.properties || {}).find(([, definition]) => definition.searchable || definition.fulltext);
  if (field) questions.push(`查詢 ${label(first)} 中「${field[1].label || field[0]}」為「請填入搜尋值」的資料。`);
  for (const mapping of mappings) {
    const relation = Object.values(mapping.relations || {}).find((item) => mappings.some((target) => target.entity === item.target?.entity));
    if (relation) {
      const target = mappings.find((item) => item.entity === relation.target.entity);
      questions.push(`先查詢 ${label(target)}，再沿資料關係查詢對應的 ${label(mapping)}。`);
      break;
    }
  }
  // Counting and grouping questions work for any domain and show off exact aggregation.
  questions.push(`${label(first)} 共有幾筆資料？`);
  const groupField = mappings.flatMap((mapping) => Object.entries(mapping.properties || {})
    .filter(([name, definition]) => definition.vocabulary || /status|type|category|department|狀態|類別|類型|部門/i.test(`${name} ${definition.label || ''}`))
    .map(([name, definition]) => [mapping, definition.label || name]))[0];
  if (groupField) questions.push(`依「${groupField[1]}」統計 ${label(groupField[0])} 的筆數。`);
  for (const mapping of mappings.slice(1, 3)) questions.push(`列出 ${label(mapping)} 的資料。`);
  return [...new Set(questions)].slice(0, 6);
}

function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === 'object') return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])]));
  return value;
}
export function modelDiff(current = [], target = []) {
  const before = new Map(current.map((item) => [item.entity, item]));
  const after = new Map(target.map((item) => [item.entity, item]));
  return [...new Set([...before.keys(), ...after.keys()])].sort().flatMap((entity) => {
    if (!before.has(entity)) return [{ entity, change: '新增' }];
    if (!after.has(entity)) return [{ entity, change: '移除' }];
    const old = before.get(entity), next = after.get(entity);
    const definition = ({ project_id: _projectId, ...value }) => canonical(value);
    if (JSON.stringify(definition(old)) === JSON.stringify(definition(next))) return [];
    const details = ['properties', 'relations'].flatMap((section) => [...new Set([...Object.keys(old[section] || {}), ...Object.keys(next[section] || {})])].filter((name) => JSON.stringify(canonical(old[section]?.[name])) !== JSON.stringify(canonical(next[section]?.[name]))).map((name) => `${section === 'properties' ? '欄位' : '關係'} ${name}`));
    return [{ entity, change: '修改', details: details.join('、') || '名稱或來源設定' }];
  });
}
