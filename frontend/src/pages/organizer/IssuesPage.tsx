import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Screen, ScreenHeader } from '@/components/ui/Screen';
import { Button } from '@/components/ui/Button';
import { Card, CardText } from '@/components/ui/Card';
import { Chip } from '@/components/ui/Chip';
import { Note } from '@/components/ui/Note';
import { confirmReviewInvitation, getReview, recordReviewInvitations } from '@/services/api';
import type { ReviewInvitation, ReviewIssue, ReviewPlan, ReviewState } from '@/services/api';
import { useApp } from '@/state/AppContext';
import { OrganizerTabs } from './OrganizerTabs';
import { coverageStatus } from './coverageStatus';
import { participantName } from './entryNames';
import styles from './IssuesPage.module.css';

const FILTERS = [
  ['all', 'Все проблемные'],
  ['manual', 'Нужен ручной разбор'],
  ['assistant', 'Поможет помощник'],
  ['pending', 'Ждём ответа'],
] as const;

type IssueFilter = (typeof FILTERS)[number][0];

const PRIORITY = { manual: 0, assistant: 1, pending: 2, ok: 3 };
const COLLEGES: Record<string, string> = {
  hiring: 'Нанимающиеся',
  sending: 'Отправляющие',
  ownership: 'Доверяющие',
  express: 'Экспресс',
};

const dateTime = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit', timeZone: 'UTC',
});
const clock = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });

interface IssueCardProps {
  issue: ReviewIssue;
  plan: ReviewPlan;
  invitations: ReviewInvitation[];
  tournamentName: string;
  busy: boolean;
  record: (gameId: string, candidateIds: string[]) => Promise<void>;
  confirm: (invitationId: string) => Promise<void>;
}

function IssueCard({ issue, plan, invitations, tournamentName, busy, record, confirm }: IssueCardProps) {
  const { organizerEntries } = useApp();
  const [omitted, setOmitted] = useState<string[]>([]);
  const start = dateTime.format(new Date(plan.start));
  const end = plan.end ? '–' + clock.format(new Date(plan.end)) : '';
  const time = start + end + ' UTC';
  const [text, setText] = useState(
    'Здравствуйте! Сможете ли вы судить поединок «' + plan.title + '» на турнире «' + tournamentName +
    '» ' + time + '? Пожалуйста, подтвердите, что сможете участвовать.',
  );
  const [copyStatus, setCopyStatus] = useState('');
  const message = useRef<HTMLTextAreaElement>(null);
  const status = coverageStatus(issue);
  const selected = issue.suggestions.filter(item => !omitted.includes(item.id));

  function judgeLabel(applicationId: string, label: string) {
    const entry = organizerEntries.find(item => item.id === applicationId);
    if (!entry) return label;
    return <Link className={styles.contact} to={'/organizer/entries/' + entry.id}>{participantName(entry)}</Link>;
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopyStatus('Текст скопирован.');
    } catch {
      message.current?.focus();
      message.current?.select();
      setCopyStatus('Текст выделен. Скопируйте его вручную.');
    }
  }

  return <Card title={plan.title}>
    <div className={styles.actions}><CardText>{time}</CardText><Chip variant={status.variant}>{status.label}</Chip></div>
    {issue.needed > 0 && <CardText>Не хватает судей в составе: {issue.needed}.</CardText>}
    {issue.reserve_needed > 0 && <CardText>Не хватает судей в резерве: {issue.reserve_needed}.</CardText>}

    {invitations.length > 0 && <ul className={styles.people}>
      {invitations.map(invitation => <li key={invitation.id} className={styles.person}>
        <span>{judgeLabel(invitation.application_id, invitation.judge_id)} · {invitation.confirmed_at ? 'Согласие получено' : 'Ждём ответа'}</span>
        {!invitation.confirmed_at && <Button variant="greenSoft" disabled={busy}
          onClick={() => void confirm(invitation.id)}>Судья подтвердил</Button>}
      </li>)}
    </ul>}

    {issue.suggestions.length > 0 && <details className={styles.details}>
      <summary>Рекомендации и приглашение</summary>
      <ul className={styles.people}>
        {issue.suggestions.map(suggestion => <li className={styles.person} key={suggestion.id}>
          <input type="checkbox" aria-label={'Выбрать ' + suggestion.label} disabled={busy}
            checked={!omitted.includes(suggestion.id)}
            onChange={event => setOmitted(previous => event.target.checked
              ? previous.filter(id => id !== suggestion.id)
              : [...previous, suggestion.id])} />
          <div>
            {judgeLabel(suggestion.id, suggestion.label)}
            <p className={styles.reason}>
              Свободен в это время по текущему распределению.
              {suggestion.reserve ? ' Может подстраховать любую коллегию в общем резерве.'
                : ' Коллегия «' + (COLLEGES[suggestion.collegium ?? ''] ?? 'состав') + '», оценка ' + suggestion.score + ' из 3.'}
            </p>
          </div>
        </li>)}
      </ul>
      {!issue.can_resolve && <CardText>Этих кандидатов недостаточно, чтобы закрыть весь дефицит.</CardText>}
      <label className={styles.messageLabel}>Текст приглашения
        <textarea ref={message} rows={4} className={styles.message} value={text}
          onChange={event => { setText(event.target.value); setCopyStatus(''); }} />
      </label>
      <div className={styles.actions}>
        <Button variant="outline" disabled={!text.trim()} onClick={() => void copy()}>Скопировать текст</Button>
        <Button disabled={busy || !selected.length}
          onClick={() => void record(plan.id, selected.map(item => item.id))}>Отметить отправку выбранным</Button>
      </div>
      <p className={styles.reason}>Отправьте сообщение сами, затем отметьте отправку.</p>
      {copyStatus && <p className={styles.reason} role="status">{copyStatus}</p>}
    </details>}

    {issue.suggestions.length === 0 && !issue.pending_count &&
      <CardText>Подходящих кандидатов по текущим заявкам нет. Слот требует ручного разбора.</CardText>}
  </Card>;
}

function ReviewIssues({ id, name, enabled }: { id: string; name?: string; enabled: boolean }) {
  const { refresh } = useApp();
  const [review, setReview] = useState<ReviewState | null>(null);
  const [loading, setLoading] = useState(enabled);
  const [filter, setFilter] = useState<IssueFilter>('all');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void getReview(id).then(data => { if (active) setReview(data); })
      .catch(() => { if (active) setError('Не удалось загрузить проблемные поединки.'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [id, enabled]);

  async function record(gameId: string, candidateIds: string[]) {
    setBusy(true);
    setError('');
    setFeedback('');
    try {
      setReview(await recordReviewInvitations(id, gameId, candidateIds));
      setFeedback('Отправка отмечена. Ждём ответа судей.');
      if (filter === 'assistant' || filter === 'manual') setFilter('pending');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Не удалось отметить отправку.');
    } finally {
      setBusy(false);
    }
  }

  async function confirm(invitationId: string) {
    setBusy(true);
    setError('');
    setFeedback('');
    try {
      setReview(await confirmReviewInvitation(id, invitationId));
      setFeedback('Согласие отмечено. Состав пересчитан.');
      try {
        await refresh();
      } catch {
        setFeedback('Согласие отмечено. Состав пересчитан. Список заявок обновится при следующей загрузке.');
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Не удалось отметить согласие.');
    } finally {
      setBusy(false);
    }
  }

  const plans = new Map(review?.plans.map(plan => [plan.id, plan]));
  const issues = (review?.issues ?? []).flatMap(issue => {
    const plan = plans.get(issue.game_id);
    const status = coverageStatus(issue);
    return plan && (filter === 'all' || filter === status.kind) ? [{ issue, plan, status }] : [];
  }).sort((a, b) => PRIORITY[a.status.kind] - PRIORITY[b.status.kind] || a.plan.start.localeCompare(b.plan.start));

  return <Screen>
    <ScreenHeader code="O5" title="Проблемные поединки" subtitle={name} />
    <OrganizerTabs tournamentId={id} active="issues" />
    {error && <Note variant="err">{error}</Note>}
    {feedback && <Note variant="success">{feedback}</Note>}
    {loading && <Note variant="info">Загружаем проблемные поединки…</Note>}
    {!loading && !review && !error && <Note variant="info">Данные для разбора по этому турниру пока недоступны.</Note>}
    {review && (review.issues.length === 0
      ? <Note variant="success">Дефицита нет. Составы и резерв по всем поединкам укомплектованы.</Note>
      : <>
        <div className={styles.actions}>
          <label>Показать <select className={styles.filter} aria-label="Фильтр проблемных поединков" value={filter}
            onChange={event => setFilter(event.target.value as IssueFilter)}>
            {FILTERS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
        </div>
        {issues.length === 0 && <Note variant="info">Под этот фильтр ничего не попало.</Note>}
        {issues.map(({ issue, plan }) => <IssueCard key={plan.id} issue={issue} plan={plan}
          invitations={(review.invitations ?? []).filter(item => item.block_id === issue.block_id)}
          tournamentName={name ?? id} busy={busy} record={record} confirm={confirm} />)}
      </>)}
  </Screen>;
}

export function IssuesPage() {
  const { id = '' } = useParams();
  const { tournaments } = useApp();
  const tournament = tournaments.find(item => item.id === id);
  return <ReviewIssues key={id} id={id} name={tournament?.name} enabled={Boolean(tournament?.reviewDemo)} />;
}
