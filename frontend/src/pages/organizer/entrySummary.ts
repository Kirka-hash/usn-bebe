import type { Application } from '@/types';

type Row = { apps: Pick<Application, 'status'>[]; name: string };

export function compareEntries(a: Row, b: Row) {
  const received = (row: Row) => row.apps.some(app => app.status === 'received');
  return Number(received(b)) - Number(received(a)) || a.name.localeCompare(b.name, 'ru');
}

export function judgeSummary(judge: Pick<Application, 'judgeScores' | 'availabilityBlockIds'>, labels: Record<string, string>) {
  const colleges = { hiring: labels.c1, sending: labels.c2, ownership: labels.c3, express: 'Экспресс' };
  const lines = Object.entries(colleges).flatMap(([key, label]) => {
    const score = judge.judgeScores?.[key];
    return score ? [label + ' ' + score.toLocaleString('ru-RU', { maximumFractionDigits: 2 })] : [];
  });
  return [...lines, 'Временных слотов: ' + judge.availabilityBlockIds.length].join(' · ');
}
