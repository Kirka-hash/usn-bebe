import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { compareEntries, judgeSummary } from './entrySummary';
import { COLLEGE_SHORT, ROLE_LABELS, STATUS_LABELS } from '@/data/mock';
import type { Application, Role } from '@/types';
import { Screen, ScreenHeader } from '@/components/ui/Screen';
import { Button } from '@/components/ui/Button';
import { Chip } from '@/components/ui/Chip';
import { Note } from '@/components/ui/Note';
import { DataTable } from '@/components/ui/DataTable';
import type { DataTableColumn } from '@/components/ui/DataTable';
import { OrganizerTabs } from './OrganizerTabs';
import { useApp } from '@/state/AppContext';
import { advisedPlayerNames, participantName } from './entryNames';
import styles from './EntriesPage.module.css';

interface EntryRow {
  key: string;
  name: string;
  apps: Application[];
  visibleApps: Application[];
}

const ROLE_FILTER_ORDER: Role[] = ['player', 'second', 'judge', 'viewer'];
const STATUS_FILTERS = ['received', 'confirmed', 'rejected'] as const;
const STATUS_VARIANTS = { received: 'warn', confirmed: 'green', rejected: 'red', withdrawn: 'gray' } as const;

export function EntriesPage() {
  const { id = '' } = useParams<{ id: string }>();
  const { organizerEntries, setEntryStatus, tournaments } = useApp();
  const [roleFilter, setRoleFilter] = useState<Role | 'all'>('all');
  const [statusFilter, setStatusFilter] = useState<Application['status'] | 'all'>('all');
  const [query, setQuery] = useState('');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<{ confirmed: number; failed: string[]; judgesConfirmed: boolean } | null>(null);

  const tournament = tournaments.find(t => t.id === id);
  const entries = useMemo(() => organizerEntries.filter(a => a.tournamentId === id), [organizerEntries, id]);
  const groups = useMemo(() => {
    const byUser = new Map<string, Application[]>();
    for (const app of entries) {
      if (app.status === 'withdrawn') continue;
      const group = byUser.get(app.userId) ?? [];
      group.push(app);
      byUser.set(app.userId, group);
    }
    return [...byUser.entries()].map(([key, apps]) => ({
      key,
      apps: apps.sort((a, b) => ROLE_FILTER_ORDER.indexOf(a.role) - ROLE_FILTER_ORDER.indexOf(b.role)),
    }));
  }, [entries]);

  const filtered: EntryRow[] = groups.flatMap(({ key, apps }) => {
    const first = apps[0];
    if (!first) return [];
    const name = participantName(first);
    const searchText = [name, first.publicId].join(' ').toLowerCase();
    const visibleApps = apps.filter(app =>
      (roleFilter === 'all' || app.role === roleFilter) &&
      (statusFilter === 'all' || app.status === statusFilter));
    if (!visibleApps.length || !searchText.includes(query.trim().toLowerCase())) return [];
    return [{ key, name, apps, visibleApps }];
  }).sort(compareEntries);

  const pending = (row: EntryRow) => row.visibleApps.filter(app => app.status === 'received' && !app.id.startsWith('usn-'));
  const visiblePending = filtered.flatMap(pending);
  const selected = visiblePending.filter(app => selectedIds.includes(app.id));
  const allSelected = visiblePending.length > 0 && selected.length === visiblePending.length;

  function select(apps: Application[], checked: boolean) {
    const ids = new Set(apps.map(app => app.id));
    setSelectedIds(prev => checked ? [...new Set([...prev, ...ids])] : prev.filter(appId => !ids.has(appId)));
  }

  async function changeStatus(apps: Application[], status: 'confirmed' | 'rejected') {
    setBusy(true);
    setResults(null);
    try {
      const outcomes = await Promise.allSettled(apps.map(app => setEntryStatus(app.id, status)));
      const failed = apps.filter((_, index) => outcomes[index]?.status === 'rejected');
      const completedIds = new Set(apps.filter((_, index) => outcomes[index]?.status === 'fulfilled').map(app => app.id));
      setSelectedIds(prev => prev.filter(appId => !completedIds.has(appId)));
      setResults({
        confirmed: status === 'confirmed' ? completedIds.size : 0,
        judgesConfirmed: status === 'confirmed' && apps.some(app => app.role === 'judge' && completedIds.has(app.id)),
        failed: failed.map(app => participantName(app) + ' · ' + ROLE_LABELS[app.role]),
      });
    } finally {
      setBusy(false);
    }
  }

  function links(row: EntryRow) {
    const second = row.apps.find(app => app.role === 'second');
    if (second) {
      const names = advisedPlayerNames(second, entries);
      return names.length ? 'Секундирует: ' + names.join(', ') : 'Игроки не выбраны';
    }
    const player = row.apps.find(app => app.role === 'player');
    if (player && tournament?.format === 'team') {
      if (player.teamStatus === 'confirmed') return 'Команда подтверждена';
      if (player.teamStatus === 'awaiting') return 'Команда: ждёт подтверждения';
      if (player.teamStatus === 'declined') return 'Напарник отклонил';
      return player.partnerId ? 'Напарник: ' + player.partnerId : player.note ?? 'Напарник не указан';
    }
    const judge = row.apps.find(app => app.role === 'judge');
    return judge ? <span className={styles.summary}>{judgeSummary(judge, COLLEGE_SHORT)}</span> : '—';
  }

  const columns: DataTableColumn<EntryRow>[] = [
    {
      key: 'select',
      title: <input type="checkbox" aria-label="Выбрать все заявки по текущему фильтру" checked={allSelected}
        ref={input => { if (input) input.indeterminate = selected.length > 0 && !allSelected; }}
        disabled={busy || !visiblePending.length} onChange={event => select(visiblePending, event.target.checked)} />,
      width: 52,
      render: row => {
        const selectable = pending(row);
        return <input type="checkbox" aria-label={'Выбрать заявки: ' + row.name}
          checked={selectable.length > 0 && selectable.every(app => selectedIds.includes(app.id))}
          ref={input => {
            if (input) {
              const count = selectable.filter(app => selectedIds.includes(app.id)).length;
              input.indeterminate = count > 0 && count < selectable.length;
            }
          }}
          disabled={busy || !selectable.length} onChange={event => select(selectable, event.target.checked)} />;
      },
    },
    {
      key: 'name', title: 'Участник', width: 215,
      render: row => <Link to={'/organizer/entries/' + row.visibleApps[0]?.id} className={styles.entryLink}>{row.name}</Link>,
    },
    { key: 'role', title: 'Роль', width: 145, render: row => row.apps.map(app => ROLE_LABELS[app.role]).join(' + ') },
    { key: 'links', title: 'Связи и доступность', width: 245, render: links },
    {
      key: 'status', title: 'Статус', width: 165,
      render: row => row.visibleApps.map(app => (
        <div key={app.id}>
          {row.visibleApps.length > 1 && ROLE_LABELS[app.role] + ': '}
          {app.role === 'judge' ? STATUS_LABELS[app.status] : <Chip variant={STATUS_VARIANTS[app.status]}>{STATUS_LABELS[app.status]}</Chip>}
        </div>
      )),
    },
    {
      key: 'actions', title: 'Действия', width: 380,
      render: row => <span className={styles.cellChips} role="group" aria-label={'Действия по заявке: ' + row.name}>
        {row.visibleApps.some(app => app.id.startsWith('usn-')) && <small>Статус меняется в USN</small>}
        {pending(row).length > 0 && <>
          <Button variant="greenSoft" disabled={busy} onClick={() => void changeStatus(pending(row), 'confirmed')}>Подтвердить</Button>
          <Button variant="dangerSoft" disabled={busy} onClick={() => void changeStatus(pending(row), 'rejected')}>Отклонить</Button>
        </>}
        <Button variant="outline" to={'/organizer/entries/' + row.visibleApps[0]?.id} arrow>Карточка</Button>
      </span>,
    },
  ];

  function resetSelection() {
    setSelectedIds([]);
    setResults(null);
  }

  return (
    <Screen>
      <ScreenHeader code="O2" title="Заявки турнира" subtitle={tournament?.name} />
      <OrganizerTabs tournamentId={id} active="entries" />
      <div className={styles.filters}>
        <select className={styles.filterSelect} value={roleFilter} disabled={busy} aria-label="Фильтр по роли"
          onChange={event => { setRoleFilter(event.target.value as Role | 'all'); resetSelection(); }}>
          <option value="all">Все роли</option>
          {ROLE_FILTER_ORDER.map(role => <option key={role} value={role}>{ROLE_LABELS[role]}</option>)}
        </select>
        <select className={styles.filterSelect} value={statusFilter} disabled={busy} aria-label="Фильтр по статусу"
          onChange={event => { setStatusFilter(event.target.value as Application['status'] | 'all'); resetSelection(); }}>
          <option value="all">Все статусы</option>
          {STATUS_FILTERS.map(status => <option key={status} value={status}>{STATUS_LABELS[status]}</option>)}
        </select>
        <input className={styles.searchInput} type="search" placeholder="Поиск по ФИО" value={query} disabled={busy}
          onChange={event => { setQuery(event.target.value); resetSelection(); }} aria-label="Поиск по ФИО" />
      </div>
      <div className={styles.actions}>
        <Chip variant="gray">Выбрано заявок: {selected.length}</Chip>
        <Button disabled={busy || !selected.length} onClick={() => void changeStatus(selected, 'confirmed')}>
          {busy ? 'Обновляем заявки…' : 'Подтвердить выбранные'}
        </Button>
      </div>
      {results && results.confirmed > 0 && <Note variant="success">Подтверждено заявок: {results.confirmed}.</Note>}
      {results?.judgesConfirmed && <Note variant="info">После подтверждения судей можно пересчитать коллегии.</Note>}
      {results && results.failed.length > 0 && <Note variant="err">Не удалось обновить: {results.failed.join('; ')}.</Note>}
      {filtered.length
        ? <DataTable columns={columns} rows={filtered} rowKey={row => row.key} caption="Заявки турнира" />
        : <p className={styles.empty}>По выбранным фильтрам заявок нет.</p>}
      <div className={styles.actions}>
        <Button to={'/organizer/competitions/' + id + '/colleges'} arrow>Перейти к коллегиям</Button>
      </div>
    </Screen>
  );
}
