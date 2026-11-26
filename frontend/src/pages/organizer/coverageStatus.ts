import type { ReviewIssue } from '@/services/api';

export function coverageStatus(issue?: ReviewIssue) {
  if (!issue) return { kind: 'ok', variant: 'green', label: 'Внимания не требует' } as const;
  if (issue.pending_count) return { kind: 'pending', variant: 'warn', label: 'Запрос отправлен, ждём ответа' } as const;
  return issue.can_resolve
    ? { kind: 'assistant', variant: 'warn', label: 'Поможет помощник' } as const
    : { kind: 'manual', variant: 'red', label: 'Нужен ручной разбор' } as const;
}
