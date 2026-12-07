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
test('suggestions include counting and grouping questions without duplicates', () => {
  const mappings = [
    { entity: 'Asset', label: '資產', properties: { status: { column: 'status', label: '狀態' } } },
    { entity: 'Room', label: '教室' },
  ];
  const questions = suggestedQuestions(mappings);
  assert.ok(questions.includes('資產 共有幾筆資料？'));
  assert.ok(questions.includes('依「狀態」統計 資產 的筆數。'));
  assert.ok(questions.includes('列出 教室 的資料。'));
  assert.equal(new Set(questions).size, questions.length);
  assert.ok(questions.length <= 6);
});
