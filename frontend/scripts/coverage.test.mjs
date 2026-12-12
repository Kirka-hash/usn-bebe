import test from 'node:test';
import assert from 'node:assert/strict';
import { prioritizedPlans } from '../src/pages/organizer/coverageStatus.ts';

test('Приоритет статуса, затем время. После ответа пересчитываем порядок', () => {
  const plans = ['ok', 'second', 'pending', 'assistant', 'manual'].map((id, i) =>
    ({ id, start: '2026-12-12T0' + (i === 1 ? 9 : i) + ':00:00Z' }));
  const issues = [{ game_id: 'second' }, { game_id: 'manual' },
    { game_id: 'assistant', can_resolve: true }, { game_id: 'pending', pending_count: 1 }];
  const ids = () => prioritizedPlans({ issues, plans }).map(p => p.id);
  assert.deepEqual(ids(), ['manual', 'second', 'assistant', 'pending', 'ok']);
  issues[1].pending_count = 1;
  assert.deepEqual(ids(), ['second', 'assistant', 'pending', 'manual', 'ok']);
  issues.splice(1, 1);
  assert.deepEqual(ids(), ['second', 'assistant', 'pending', 'ok', 'manual']);
});
