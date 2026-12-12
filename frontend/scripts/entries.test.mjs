import test from 'node:test';
import assert from 'node:assert/strict';
import { compareEntries, judgeSummary } from '../src/pages/organizer/entrySummary.ts';

test('Группа с новой заявкой выше, затем русское ФИО', () => {
  const row = (name, ...statuses) => ({ name, apps: statuses.map(status => ({status})) });
  const rows = [row('А', 'confirmed'), row('Я', 'confirmed', 'received'), row('Б', 'received')];
  assert.deepEqual(rows.sort(compareEntries).map(r => r.name), ['Б', 'Я', 'А']);
});

test('Средние оценки и слоты, без подстановки пустых оценок', () => {
  const app = { availabilityBlockIds: ['a', 'b'] };
  assert.equal(judgeSummary(app, {}), 'Временных слотов: 2');
  app.judgeScores = { hiring: 2.5, express: 3 };
  assert.equal(judgeSummary(app, {c1: 'Нанимающиеся'}), 'Нанимающиеся 2,5 · Экспресс 3 · Временных слотов: 2');
});
