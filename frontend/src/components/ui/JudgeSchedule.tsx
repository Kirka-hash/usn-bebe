import { Card } from './Card';
import type { AvailabilityBlock } from '@/types';
import styles from './JudgeSchedule.module.css';

const clock = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });
const date = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', timeZone: 'UTC' });

export function JudgeSchedule({ slots, title = "Выбранное время судейства" }: { slots: AvailabilityBlock[]; title?: string }) {
  if (!slots.length) return null;
  const ranges = slots.flatMap(slot => slot.start && slot.end
    ? [{ start: new Date(slot.start), end: new Date(slot.end) }] : [])
    .sort((a, b) => +a.start - +b.start);
  const first = ranges[0]?.start;
  let end = ranges[0]?.end;
  let gaps = false;
  for (const next of ranges.slice(1)) {
    if (end && next.start > end) gaps = true;
    if (!end || next.end > end) end = next.end;
  }
  const multipleDays = first && end && first.toISOString().slice(0, 10) !== end.toISOString().slice(0, 10);
  const label = (value: Date) => (multipleDays ? date.format(value) + ' ' : '') + clock.format(value);
  return <Card title={title}>
    {first && end && ranges.length === slots.length && <p>
      С {label(first)} до {label(end)} UTC{gaps ? ' · с перерывами' : ''}
    </p>}
    <details className={styles.schedule} open={ranges.length !== slots.length ? true : undefined}>
      <summary>Показать выбранные временные слоты</summary>
      <ul>{slots.map(slot => <li key={slot.id}>{slot.time} · {slot.title}</li>)}</ul>
    </details>
  </Card>;
}
