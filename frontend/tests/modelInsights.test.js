import test from 'node:test';
import assert from 'node:assert/strict';
import { modelDiff, suggestedQuestions } from '../src/modelInsights.js';

test('suggestions are driven by arbitrary domain definitions and relation direction', () => {
  const mappings = [
    { entity: 'Book', label: '館藏', properties: { title: { column: 'title', searchable: true } } },
    { entity: 'Loan', label: '借閱紀錄', relations: { book: { target: { entity: 'Book' } } } },
  ];
  assert.deepEqual(suggestedQuestions([]), []);
  assert.equal(suggestedQuestions(mappings)[2], '先查詢 館藏，再沿資料關係查詢對應的 借閱紀錄。');
  assert.ok(suggestedQuestions(mappings)[1].includes('請填入搜尋值'));
});
test('version diff detects modifications to id properties and ignores only project metadata', () => {
  const before = [{ entity: 'Item', project_id: 'p', properties: { id: { column: 'id' } } }];
  const changed = [{ entity: 'Item', properties: { id: { column: 'code' } } }];
  assert.equal(modelDiff(before, changed)[0].details, '欄位 id');
  assert.deepEqual(modelDiff(before, [{ entity: 'Item', properties: { id: { column: 'id' } } }]), []);
  assert.deepEqual(modelDiff(before, [{ entity: 'Other' }]).map((item) => item.change), ['移除', '新增']);
});
