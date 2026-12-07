// Pure helpers for the add / connect data wizard (BuildPage).
export function toPascalCase(value) {
  return value
    .replace(/[_\-\s]+(.)?/g, (_, chr) =>
      chr ? chr.toUpperCase() : ''
    )
    .replace(/^(.)/, (chr) =>
      chr.toUpperCase()
    );
}

export function mapColumnType(type = '') {
  const value = type.toUpperCase();

  if (
    value.includes('INT') ||
    value.includes('REAL') ||
    value.includes('NUM') ||
    value.includes('DECIMAL') ||
    value.includes('FLOAT') ||
    value.includes('DOUBLE')
  ) {
    return 'number';
  }

  if (
    value.includes('BOOL')
  ) {
    return 'boolean';
  }

  return 'string';
}

export function mappingKey(entity) {
  return `${entity.sourceId || 'adhoc'}::${entity.sourceTable}`;
}

export function applyEntityTemplate(sourceEntity, definition, allTemplateRelations = [], availableEntities = []) {
  if (!definition) return sourceEntity;
  const columnByLowerName = new Map(sourceEntity.properties.map((property) => [property.column.toLowerCase(), property.column]));
  const propertyByColumn = new Map();
  Object.entries(definition.properties || {}).forEach(([propertyName, propertyDefinition]) => {
    const column = (propertyDefinition.columns || []).map((candidate) => columnByLowerName.get(candidate.toLowerCase())).find(Boolean);
    if (column) propertyByColumn.set(column, { propertyName, type: propertyDefinition.type });
  });
  const usedNames = new Set();
  const properties = sourceEntity.properties.map((property) => {
    const match = propertyByColumn.get(property.column);
    const name = match?.propertyName || property.property;
    if (usedNames.has(name)) return property;
    usedNames.add(name);
    return { ...property, property: name, type: match?.type || property.type };
  });
  const primaryKey = (definition.primary_key_candidates || []).map((candidate) => columnByLowerName.get(candidate.toLowerCase())).find(Boolean) || sourceEntity.primaryKey;
  const columnFor = (entity, propertyName) => {
    const property = entity.properties?.find?.((item) => item.property === propertyName);
    if (property) return property.column;
    return entity.properties?.[propertyName]?.column;
  };
  const templateRelations = allTemplateRelations.filter((relation) => relation.source_entity === definition.entity);
  const suggestedRelations = templateRelations.flatMap((relation) => {
    const target = availableEntities.find((item) => item.entity === relation.target_entity);
    const foreignKey = columnFor({ ...sourceEntity, properties }, relation.source_property);
    const targetKey = target && columnFor(target, relation.target_property);
    if (!foreignKey || !targetKey) return [];
    return [{ name: relation.relation_name, label: relation.relation_name, relationshipType: relation.relation_name.toUpperCase(), foreignKey, targetEntity: relation.target_entity, targetKey, displayProperty: relation.display_property || relation.target_property }];
  });
  const existingRelations = sourceEntity.relations || [];
  const relations = existingRelations.map((relation) => {
    const equivalent = suggestedRelations.find((suggestion) => suggestion.foreignKey === relation.foreignKey && suggestion.targetEntity === relation.targetEntity && suggestion.targetKey === relation.targetKey);
    return equivalent ? { ...relation, ...equivalent } : relation;
  });
  suggestedRelations.forEach((suggestion) => {
    if (!relations.some((relation) => relation.name === suggestion.name || (relation.foreignKey === suggestion.foreignKey && relation.targetEntity === suggestion.targetEntity && relation.targetKey === suggestion.targetKey))) relations.push(suggestion);
  });
  return { ...sourceEntity, entity: definition.entity, label: definition.label, nodeLabel: definition.entity, primaryKey, properties, relations };
}

export function applyMappingTemplate(sourceEntities, template, availableEntities = []) {
  if (!template) return sourceEntities;
  const templateEntities = template.entities || [];
  const mapped = sourceEntities.map((sourceEntity) => {
    const tableName = sourceEntity.sourceTable.toLowerCase();
    const definition = templateEntities.find((candidate) => (candidate.table_candidates || []).some((name) => name.toLowerCase() === tableName));
    return definition ? applyEntityTemplate(sourceEntity, definition) : sourceEntity;
  });
  return mapped.map((sourceEntity) => {
    const definition = templateEntities.find((candidate) => candidate.entity === sourceEntity.entity);
    return definition ? applyEntityTemplate(sourceEntity, definition, template.relations, [...mapped, ...availableEntities]) : sourceEntity;
  });
}

export const steps = [
  '選擇資料來源',
  '選擇要使用的資料',
  '命名資料類型與欄位',
  '確認資料關係',
  '檢查模型',
  '發布並探索',
];

export function readBuildDraft(projectId) {
  if (!projectId || typeof window === 'undefined') return null;
  try {
    const raw = window.sessionStorage.getItem(`sogavkg:builder-draft:${projectId}`);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function restoredSelectionKeys(draft) {
  const selected = draft?.selectedTables || [];
  return selected.map((key) => {
    if (String(key).includes('::')) return key;
    const entity = (draft?.entities || []).find((item) => item.sourceTable === key);
    return entity ? mappingKey(entity) : key;
  });
}
