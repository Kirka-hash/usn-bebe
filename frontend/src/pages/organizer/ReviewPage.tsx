import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { Screen, ScreenHeader } from '@/components/ui/Screen';
import { Button } from '@/components/ui/Button';
import { Card, CardText } from '@/components/ui/Card';
import { Chip } from '@/components/ui/Chip';
import { Note } from '@/components/ui/Note';
import { DataTable } from '@/components/ui/DataTable';
import type { DataTableColumn } from '@/components/ui/DataTable';
import { getReview } from '@/services/api';
import type { ReviewPlan, ReviewState } from '@/services/api';
import { useApp } from '@/state/AppContext';
import { OrganizerTabs } from './OrganizerTabs';
import { coverageStatus } from './coverageStatus';
import styles from './CollegesPage.module.css';

const colleges = [
  ['hiring', 'Нанимающиеся'],
  ['sending', 'Отправляющие'],
  ['ownership', 'Доверяющие'],
] as const;

const when = (start: string) => start.slice(8, 10) + '.' + start.slice(5, 7) + ' ' + start.slice(11, 16) + ' UTC';

export function ReviewPage() {
  const { id = '' } = useParams();
  const { tournaments } = useApp();
  const [review, setReview] = useState<ReviewState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [formed, setFormed] = useState(false);
  const [approved, setApproved] = useState(false);
  const [showReasons, setShowReasons] = useState(false);
  const [selected, setSelected] = useState('');
  async function calculate() {
    setBusy(true);
    setError('');
    try {
      setReview(await getReview(id));
      setFormed(true);
      setApproved(false);
      setSelected('');
    } catch {
      setError('Не удалось собрать предложение.');
    } finally {
      setBusy(false);
    }
  }

  function replaceWithReserve(planId: string, judgeId: string, reserveId: string) {
    if (!review) return;
    const plan = review.plans.find(item => item.id === planId);
    const original = plan?.proposal.assignments.find(item => item.judge_id === judgeId);
    if (!plan || !original || !plan.proposal.reserve.includes(reserveId)) return;
    const score = plan.reserve_scores[reserveId]?.[original.collegium];
    if (!score) return;

    const reserve = plan.proposal.reserve.filter(id => id !== reserveId);
    const assignments = plan.proposal.assignments.map(item => item.judge_id === judgeId ? {
      ...item, judge_id: reserveId, score, reasons: ['общий резерв заменил судью после сбоя связи'],
    } : item);
    const reserveNeeded = Math.max(0, review.reserve - reserve.length);
    const issues = review.issues.filter(issue => issue.game_id !== planId);
    if (reserveNeeded > 0) {
      const previous = review.issues.find(issue => issue.game_id === planId);
      issues.push({ game_id: planId, block_id: plan.block_id ?? '', needed: 0, reserve_needed: reserveNeeded,
        pending_count: previous?.pending_count,
        suggestions: [], can_resolve: false });
    }
    setReview({
      ...review,
      issues,
      plans: review.plans.map(item => item.id === planId ? {
        ...item, proposal: { ...plan.proposal, assignments, reserve },
      } : item),
    });
    setApproved(false);
    setShowReasons(true);
  }

  const target = review?.plans.find(p => p.id === selected);
  const firstReserve = target?.proposal.reserve[0];
  const columns: DataTableColumn<ReviewPlan>[] = [
    { key: 'duel', title: 'Поединок', width: 265, render: p => <div>{p.title}<br />{when(p.start)}</div> },
    ...colleges.map(([key, title]) => ({
      key, title, width: 215, render: (p: ReviewPlan) => {
        const names = p.proposal.assignments.filter(a => a.collegium === key)
          .map(a => a.judge_id + ' (' + a.score + ')').join(' · ');
        const missing = p.proposal.missing[key] ?? 0;
        const status = coverageStatus(review?.issues.find(issue => issue.game_id === p.id));
        return <div>{names || '—'} {missing > 0 && <Chip variant={status.variant}>Не хватает {missing}</Chip>}</div>;
      },
    })),
    { key: 'reserve', title: 'Резерв', width: 135, render: p => p.proposal.reserve.join(', ') || '—' },
    { key: 'status', title: 'Статус', width: 175, render: p => {
      const status = coverageStatus(review?.issues.find(issue => issue.game_id === p.id));
      return <Chip variant={status.variant}>{status.label}</Chip>;
    } },
  ];

  return <Screen>
    <ScreenHeader code="O4" title="Коллегии — предложение ИИ" subtitle={tournaments.find(t => t.id === id)?.name} />
    <OrganizerTabs tournamentId={id} active="colleges" />
    {error && <Note variant="err">{error}</Note>}
    <div className={styles.actions}>
      <Button onClick={() => void calculate()} disabled={busy}>{formed ? 'Пересчитать' : 'Сформировать предложение'}</Button>
      {review && <Button variant="greenSoft" onClick={() => setApproved(true)} disabled={approved || review.issues.length > 0}>
        {approved ? 'Распределение утверждено' : 'Утвердить распределение'}
      </Button>}
    </div>
    {review && <>
      <Note variant="info">Состав: {review.panel_size}. Резерв: {review.reserve}. Общий резерв участвует в поединке и может заменить основного судью любой коллегии. Подбор учитывает доступность, пересечения и учебные оценки.</Note>
      {review.issues.length > 0 && <Note variant="warn">Закройте дефицит перед утверждением.</Note>}
      <DataTable columns={columns} rows={review.plans} rowKey={p => p.id} caption="Коллегии по поединкам" />
      <Card title="Объяснение">
        <label>Поединок <select aria-label="Поединок" value={selected} onChange={event => { setSelected(event.target.value); setShowReasons(false); }}>
          <option value="">Выберите поединок</option>
          {review.plans.map(plan => <option key={plan.id} value={plan.id}>{plan.title}</option>)}
        </select></label>
        {target?.complete && !firstReserve && review.reserve > 0 && (
          <Note variant="warn">Основной состав собран. Нужен судья в общий резерв.</Note>
        )}
        {target?.complete && firstReserve && (
          <label>Замена после сбоя связи <select aria-label="Заменить судью резервным" value="" onChange={event => {
            if (event.target.value) replaceWithReserve(target.id, event.target.value, firstReserve);
          }}>
            <option value="">Выберите судью для замены</option>
            {target.proposal.assignments.map(a => <option key={a.judge_id} value={a.judge_id}>{a.judge_id}</option>)}
          </select></label>
        )}
        <Button variant="outline" onClick={() => setShowReasons(true)} disabled={!target}>Почему так?</Button>
        {showReasons && target?.proposal.assignments.map(a => <CardText key={a.judge_id}>
          {a.judge_id} · {colleges.find(([key]) => key === a.collegium)?.[1]} — {a.reasons.join(', ')}.
        </CardText>)}
      </Card>
    </>}
  </Screen>;
}
