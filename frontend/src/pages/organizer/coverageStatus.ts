import type { ReviewIssue, ReviewState } from '@/services/api';

export const PRIORITY = { manual: 0, assistant: 1, pending: 2, ok: 3 };

export function coverageStatus(issue?: ReviewIssue) {
  if (!issue) return { kind: 'ok', variant: 'green', label: 'Внимания не требует' } as const;
  if (issue.pending_count) return { kind: 'pending', variant: 'warn', label: 'Запрос отправлен, ждём ответа' } as const;
  return issue.can_resolve
    ? { kind: 'assistant', variant: 'warn', label: 'Поможет помощник' } as const
    : { kind: 'manual', variant: 'red', label: 'Нужен ручной разбор' } as const;
}

export function prioritizedPlans(review: ReviewState) {
  const issues = new Map(review.issues.map(issue => [issue.game_id, issue]));
  const rank = (id: string) => PRIORITY[coverageStatus(issues.get(id)).kind];
  return [...review.plans].sort((a, b) => rank(a.id) - rank(b.id)
    || Date.parse(a.start) - Date.parse(b.start));
}
