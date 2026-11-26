import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { COLLEGE_SHORT, JUDGE_SCORES, STATUS_LABELS } from '@/data/mock';
import type { Application, Tournament } from '@/types';
import { avgScore } from '@/utils/judges';
import { Screen, ScreenHeader } from '@/components/ui/Screen';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Chip } from '@/components/ui/Chip';
import { Note } from '@/components/ui/Note';
import { DataTable } from '@/components/ui/DataTable';
import type { DataTableColumn } from '@/components/ui/DataTable';
import { getReview } from '@/services/api';
import type { RegistrationBalance, ReviewPlan, ReviewState } from '@/services/api';
import { useApp } from '@/state/AppContext';
import { OrganizerTabs } from './OrganizerTabs';
import { participantName } from './entryNames';
import { coverageStatus } from './coverageStatus';
import styles from './AvailabilityPage.module.css';

type View = 'overview' | 'registered' | 'candidates';

const VIEWS: { id: View; label: string }[] = [
  { id: 'overview', label: 'Обзор поединков' },
  { id: 'registered', label: 'Зарегистрированные судьи' },
  { id: 'candidates', label: 'Кандидаты для приглашения' },
];

const POSITIONS = [
  ['hiring', COLLEGE_SHORT.c1],
  ['sending', COLLEGE_SHORT.c2],
  ['ownership', COLLEGE_SHORT.c3],
  ['express', 'Экспресс'],
] as const;

const utcDate = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', timeZone: 'UTC' });
const utcTime = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });
const scoreFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 });

function gameTime(start: string, end?: string | null) {
  const first = new Date(start);
  const beginning = utcDate.format(first) + ' ' + utcTime.format(first);
  if (!end) return beginning;
  const last = new Date(end);
  const lastDate = utcDate.format(last);
  return beginning + '–' + (utcDate.format(first) === lastDate ? '' : lastDate + ' ') + utcTime.format(last);
}

function judgeSeats(plan: ReviewPlan) {
  return POSITIONS.flatMap(([id, label]) => [
    ...plan.proposal.assignments.filter(assignment => assignment.collegium === id).map(assignment => ({
      id: assignment.judge_id,
      label,
    })),
    ...Array.from({ length: plan.proposal.missing[id] ?? 0 }, () => ({ id: '', label })),
  ]);
}

function Balance({ review }: { review: ReviewState }) {
  const rows = review.registration_balance ?? [];
  if (!review.judge_registration_open || !rows.length) return null;

  const columns: DataTableColumn<RegistrationBalance>[] = [
    { key: 'time', title: 'Временной слот (UTC)', width: 260,
      render: row => <div>{gameTime(row.start, row.end)}<br />{row.title}</div> },
    ...POSITIONS.filter(([id]) => Object.hasOwn(rows[0]?.colleges ?? {}, id))
      .map(([id, label]): DataTableColumn<RegistrationBalance> => ({
        key: id, title: label, width: 140, render: row => {
          const group = row.colleges[id];
          if (!group) return '—';
          const difference = group.strong - group.needed;
          return <div>{group.strong} / {group.needed}
            <br />{difference < 0 ? <strong>Не хватает {Math.abs(difference)}</strong>
              : difference > 0 ? 'Сверх потребности: ' + difference : 'По потребности'}
          </div>;
        },
      })),
    { key: 'unique', title: 'Судей с оценкой', width: 155,
      render: row => <div>{row.strong_judges} / {row.needed_judges}
        {row.unrated > 0 && <><br />Без оценок: {row.unrated}</>}</div> },
  ];

  return <Card title="Баланс коллегий при открытой регистрации">
    <Note variant="info">
      Считаем заявки с оценкой от {review.strong_score} баллов. Судья может учитываться в нескольких коллегиях,
      поэтому отдельно показано число разных судей.
    </Note>
    <DataTable caption="Баланс коллегий по временным слотам" columns={columns} rows={rows} rowKey={row => row.block_id} />
  </Card>;
}

function Overview({ tournament, entries }: { tournament: Tournament; entries: Application[] }) {
  const { id, reviewDemo } = tournament;
  const [review, setReview] = useState<ReviewState | null>(null);
  const [loading, setLoading] = useState(Boolean(reviewDemo));
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!reviewDemo) return;
    let active = true;
    setLoading(true);
    setError(false);
    void getReview(id).then(data => {
      if (active) setReview(data);
    }).catch(() => {
      if (active) { setReview(null); setError(true); }
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [id, reviewDemo, entries]);

  if (loading) return <Note variant="info">Загружаем составы поединков…</Note>;
  if (error) return <Note variant="err">Не удалось загрузить составы поединков.</Note>;
  if (!review) {
    const games = [...(tournament.games ?? [])].sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
    return <>
      <Note variant="info">{games.length ? 'Расписание загружено. Данных для показа судейского состава пока нет.' : 'Расписание поединков пока недоступно.'}</Note>
      {games.length > 0 && <DataTable caption="Расписание поединков" rows={games} rowKey={game => game.id} columns={[
        { key: 'time', title: 'Время (UTC)', width: 225, render: game => gameTime(game.start, game.end) },
        { key: 'game', title: 'Поединок', width: 290, render: game => game.title || 'Поединок' },
      ]} />}
    </>;
  }

  const entriesById = new Map(entries.map(entry => [entry.id, entry]));
  const issues = new Map(review.issues.map(issue => [issue.game_id, issue]));
  const plans = [...review.plans].sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  const seats = new Map(plans.map(plan => [plan.id, judgeSeats(plan)]));

  function position(plan: ReviewPlan, label: string, judgeId?: string) {
    const entry = judgeId ? entriesById.get(review?.judges?.[judgeId] ?? '') : undefined;
    const issue = issues.get(plan.id);
    if (entry) return <div className={styles.position}><Link to={'/organizer/entries/' + entry.id}>{participantName(entry)}</Link>
      <small>{label}</small></div>;
    if (judgeId) return <div className={styles.position}>{judgeId}<small>{label}</small></div>;
    return <div className={styles.position} data-coverage={coverageStatus(issue).variant}>Свободно<small>{label}</small></div>;
  }

  const columns: DataTableColumn<ReviewPlan>[] = [
    { key: 'time', title: 'Время (UTC)', width: 180, render: plan => gameTime(plan.start, plan.end) },
    { key: 'game', title: 'Поединок', width: 180, render: plan => plan.title },
    { key: 'status', title: 'Статус', width: 175, render: plan => {
      const issue = issues.get(plan.id);
      const status = coverageStatus(issue);
      const label = <Chip variant={status.variant}>{status.label}</Chip>;
      return issue ? <Link to={'/organizer/competitions/' + id + '/issues'}>{label}</Link> : label;
    } },
    ...Array.from({ length: review.panel_size }, (_, index): DataTableColumn<ReviewPlan> => ({
      key: 'judge' + index, title: 'Судья ' + (index + 1), width: 140,
      render: plan => {
        const seat = seats.get(plan.id)?.[index];
        return position(plan, seat?.label ?? '', seat?.id);
      },
    })),
    ...Array.from({ length: review.reserve }, (_, index): DataTableColumn<ReviewPlan> => ({
      key: 'reserve' + index, title: 'Резерв ' + (index + 1), width: 140,
      render: plan => position(plan, 'Резерв', plan.proposal.reserve[index]),
    })),
  ];

  return <>
    <Note variant="info">
      Предварительный состав по текущим заявкам. Зелёный — внимания не требует, жёлтый — поможет помощник, красный — нужен ручной разбор.
    </Note>
    <Balance review={review} />
    <div className={styles.overview}>
      <DataTable caption="Судейские составы поединков" columns={columns} rows={plans} rowKey={plan => plan.id} />
    </div>
  </>;
}

function Registered({ tournament, entries }: { tournament: Tournament; entries: Application[] }) {
  const [query, setQuery] = useState('');
  const blocks = tournament.allAvailabilityBlocks ?? tournament.availabilityBlocks;
  const rows = entries.filter(entry =>
    [participantName(entry), entry.publicId].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  ).sort((a, b) => participantName(a).localeCompare(participantName(b), 'ru'));

  const columns: DataTableColumn<Application>[] = [
    { key: 'name', title: 'Судья', width: 240,
      render: entry => <Link to={'/organizer/entries/' + entry.id}>{participantName(entry)}</Link> },
    { key: 'status', title: 'Статус заявки', width: 160, render: entry => STATUS_LABELS[entry.status] },
    { key: 'slots', title: 'Выбранные временные слоты (UTC)', width: 520, render: entry => {
      const selected = blocks.filter(block => entry.availabilityBlockIds.includes(block.id));
      return selected.length
        ? <ul className={styles.slots}>{selected.map(block => <li key={block.id}>{block.time} · {block.title}</li>)}</ul>
        : 'Нет данных о выбранных временных слотах';
    } },
  ];

  return <>
    <input className={styles.search} type="search" placeholder="Поиск по имени судьи" aria-label="Поиск по имени судьи"
      value={query} onChange={event => setQuery(event.target.value)} />
    {rows.length > 0
      ? <DataTable caption="Зарегистрированные судьи" columns={columns} rows={rows} rowKey={entry => entry.id} />
      : <Note variant="info">{query.trim() ? 'По этому запросу судей нет.' : 'Заявок судей пока нет.'}</Note>}
  </>;
}

function Candidates({ tournament, entries }: { tournament: Tournament; entries: Application[] }) {
  if (!tournament.reviewDemo) return <Note variant="info">Для этого соревнования каталог кандидатов и экспертные оценки ещё не подключены.</Note>;

  const registered = new Set(entries.flatMap(entry => [entry.userId, entry.publicId]));
  const rows = JUDGE_SCORES.filter(judge => !registered.has(judge.judgeId))
    .map(judge => {
      const scores = Object.values(judge.scores).map(avgScore);
      return { ...judge, rating: Math.max(...scores) };
    })
    .sort((a, b) => b.rating - a.rating || a.judgeId.localeCompare(b.judgeId));

  return <>
    <Note variant="info">Источник оценок — учебный каталог прототипа. Сортировка по наивысшему среднему баллу двух экспертов среди коллегий.</Note>
    {rows.length > 0 ? <DataTable caption="Судьи без заявки на соревнование" rows={rows} rowKey={row => row.judgeId} columns={[
      { key: 'judge', title: 'Судья', width: 185, render: row => row.judgeId },
      { key: 'club', title: 'Школа / клуб', width: 225, render: row => row.club },
      { key: 'score', title: 'Наивысший балл', width: 150, render: row => scoreFormat.format(row.rating) },
      { key: 'status', title: 'Статус заявки', width: 140, render: () => 'Нет заявки' },
    ]} /> : <Note variant="info">Все судьи из учебного каталога уже подали заявки.</Note>}
  </>;
}

export function AvailabilityPage() {
  const { id = '' } = useParams<{ id: string }>();
  const { tournaments, organizerEntries } = useApp();
  const [view, setView] = useState<View>('overview');
  const tournament = tournaments.find(t => t.id === id);
  const entries = useMemo(
    () => organizerEntries.filter(entry => entry.tournamentId === id && entry.role === 'judge'),
    [organizerEntries, id],
  );
  const active = entries.filter(entry => entry.status === 'received' || entry.status === 'confirmed');

  return (
    <Screen>
      <ScreenHeader code="O3" title="Доступность судей" subtitle={tournament?.name} />
      <OrganizerTabs tournamentId={id} active="availability" />
      {!tournament ? <Note variant="err">Турнир не найден.</Note> : <>
        <div className={styles.actions} role="group" aria-label="Виды доступности судей">
          {VIEWS.map(item => <Button key={item.id} variant={view === item.id ? 'primary' : 'outline'}
            aria-pressed={view === item.id} onClick={() => setView(item.id)}>{item.label}</Button>)}
        </div>
        {view === 'overview' && <Overview key={id} tournament={tournament} entries={entries} />}
        {view === 'registered' && <Registered key={id} tournament={tournament} entries={active} />}
        {view === 'candidates' && <Candidates tournament={tournament} entries={entries} />}
      </>}
    </Screen>
  );
}
