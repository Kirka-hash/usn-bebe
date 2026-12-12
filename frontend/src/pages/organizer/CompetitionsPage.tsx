import { DataTable } from '@/components/ui/DataTable';
import type { DataTableColumn } from '@/components/ui/DataTable';
import { Screen, ScreenHeader } from '@/components/ui/Screen';
import { Button } from '@/components/ui/Button';
import { Chip } from '@/components/ui/Chip';
import { Note } from '@/components/ui/Note';
import { ROLE_LABELS } from '@/data/mock';
import type { Tournament } from '@/types';
import { useApp } from '@/state/AppContext';
import { importOrganizerArchive } from '@/services/api';
import styles from './CompetitionsPage.module.css';

const FORMAT_LABELS: Record<Tournament['format'], string> = {
  classic: 'Классика',
  team: 'Командный',
  express: 'Экспресс',
};

/**
 * Список соревнований со сводкой. Данные — из состояния приложения:
 * демо-турниры + созданные организатором (сохраняются между сессиями).
 * Создание нового турнира — форма «Новый турнир» в приложении.
 */
export function CompetitionsPage() {
  const { tournaments, organizerLogout, organizerEntries, refresh } = useApp();
  const navigate = useNavigate();
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState('');

  async function importArchive(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const file = fields.get('archive');
    if (!(file instanceof File) || !file.size) return;
    setImportError('');
    setImporting(true);
    try {
      const result = await importOrganizerArchive(file, String(fields.get('schedule')).trim(),
        String(fields.get('answers')).trim(), String(fields.get('panel')), String(fields.get('reserve')),
        String(fields.get('expressReserve')), fields.get('responses'));
      await refresh();
      navigate('/organizer/competitions/' + result.competition_id + '/availability', { state: { warnings: result.warnings } });
    } catch (error) {
      setImportError(error instanceof Error ? error.message : 'Не удалось загрузить архив.');
    } finally {
      setImporting(false);
    }
  }

  const columns: ReadonlyArray<DataTableColumn<Tournament>> = [
    { key: 'name', title: 'Соревнование', width: 300, render: (t) => t.name },
    {
      key: 'format',
      title: 'Формат',
      width: 140,
      render: (t) => FORMAT_LABELS[t.format],
    },
    { key: 'dates', title: 'Даты', width: 140, render: (t) => t.dates },
    {
      key: 'roles',
      title: 'Роли открыты',
      width: 200,
      render: (t) => {
        const open = t.roleWindows.filter((w) => w.open);
        const playersClosed = !t.roleWindows.find((w) => w.role === 'player')?.open;
        if (open.length === t.roleWindows.length) return <Chip variant="green">4 из 4</Chip>;
        if (open.length === 0) return <Chip variant="warn">Все закрыты</Chip>;
        if (playersClosed) return <Chip variant="warn">Игроки закрыты</Chip>;
        return <Chip variant="green">{open.map((w) => ROLE_LABELS[w.role]).join(', ')}</Chip>;
      },
    },
    {
      key: 'entries',
      title: 'Заявки (игр/суд/сек/зр)',
      width: 180,
      render: (t) => (['player', 'judge', 'second', 'viewer'] as const)
        .map(role => organizerEntries.filter(a => a.tournamentId === t.id && a.role === role && a.status !== 'withdrawn').length)
        .join(' / '),
    },
    {
      key: 'actions',
      title: ' ',
      width: 170,
      render: (t) => (
        <span className={styles.cellChips}>
          {(t.allAvailabilityBlocks ?? t.availabilityBlocks).some(b => b.parallelDuels > 0) && (() => {
            const deficit = (t.allAvailabilityBlocks ?? t.availabilityBlocks).filter(b => b.parallelDuels > 0 && organizerEntries.filter(a =>
              a.tournamentId === t.id && a.role === 'judge' && a.status !== 'withdrawn' &&
              a.status !== 'rejected' && a.availabilityBlockIds.includes(b.id)).length < b.parallelDuels * (b.panelSize + b.reserve)).length;
            return <Chip variant="gray">{deficit ? 'Недобор по заявкам: ' + deficit : 'По заявкам судей хватает'}</Chip>;
          })()}
          <Button variant="outline" to={`/organizer/competitions/${t.id}/entries`} arrow>
            Открыть
          </Button>
        </span>
      ),
    },
  ];

  return (
    <Screen>
      <ScreenHeader code="O1" title="Соревнования" />

      <div className={styles.topRow}>
        <Button variant="soft" onClick={organizerLogout}>
          Выйти из кабинета
        </Button>
      </div>

      <Note variant="info">Соревнования создаются в системе USN. Здесь отображаются данные нашего API.</Note>

      <details className={styles.importArchive}>
        <summary>Тест на обезличенном архиве Excel</summary>
        <form onSubmit={event => void importArchive(event)}>
          <label>Архив Excel <input name="archive" type="file" accept=".xlsx" required /></label>
          <label>Файл ответов судей (если отдельно) <input name="responses" type="file" accept=".xlsx" /></label>
          <label>Лист расписания <input name="schedule" maxLength={31} placeholder="Если несколько листов" /></label>
          <label>Лист ответов судей <input name="answers" maxLength={31} placeholder="Для одной вкладки отдельно не нужен" /></label>
          <label>Судей в составе <select name="panel" defaultValue="9">
            <option value="9">9</option><option value="7">7</option><option value="5">5</option>
          </select></label>
          <label>Судей в резерве <input name="reserve" type="number" min="0" defaultValue="3" required /></label>
          <label>Резерв экспресса в смешанном турнире <input name="expressReserve" type="number" min="0" defaultValue="1" required /></label>
          <Button type="submit" disabled={importing}>{importing ? 'Загружаем…' : 'Загрузить и открыть'}</Button>
        </form>
        {importError && <Note variant="err">{importError}</Note>}
      </details>

      <DataTable columns={columns} rows={tournaments} rowKey={(t) => t.id} caption="Список соревнований" />

      {tournaments.length === 0 && <Note variant="info">Соревнований пока нет.</Note>}
    </Screen>
  );
}
import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
