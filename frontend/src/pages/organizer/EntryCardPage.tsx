import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import {
  COLLEGE_ORDER,
  COLLEGE_SHORT,
  EXPRESS_COLUMN_TITLE,
  ROLE_LABELS,
  STATUS_LABELS,
  judgeScoresFor,
} from '@/data/mock';
import type { ChipVariant } from '@/components/ui/Chip';
import { Screen, ScreenHeader } from '@/components/ui/Screen';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Chip } from '@/components/ui/Chip';
import { JudgeSchedule } from '@/components/ui/JudgeSchedule';
import { Note } from '@/components/ui/Note';
import { DataTable } from '@/components/ui/DataTable';
import type { DataTableColumn } from '@/components/ui/DataTable';
import { useApp } from '@/state/AppContext';
import { getOrganizerTournament } from '@/services/api';
import type { Tournament } from '@/types';
import { advisedPlayerNames } from './entryNames';
import styles from './EntryCardPage.module.css';

const STATUS_VARIANTS: Record<keyof typeof STATUS_LABELS, ChipVariant> = {
  received: 'warn',
  confirmed: 'green',
  rejected: 'red',
  withdrawn: 'gray',
};

interface ScoreRow {
  expert: 'ОС' | 'КС';
  c1: string;
  c2: string;
  c3: string;
  express: string;
}

/**
 * O2a · Карточка участника — полные данные заявки, оценки экспертов (ОС/КС),
 * доступность судьи, история изменений. Резерв в MVP нет — не показываем.
 */
export function EntryCardPage() {
  const { entryId = '' } = useParams<{ entryId: string }>();
  const { organizerEntries, setEntryStatus, tournaments } = useApp();
  const application = organizerEntries.find((a) => a.id === entryId);
  const tournamentId = application?.tournamentId;
  const [detail, setDetail] = useState<Tournament>();
  const tournament = detail && detail.id === tournamentId ? detail : tournaments.find(t => t.id === tournamentId);
  useEffect(() => {
    let active = true;
    if (tournamentId && application?.role === 'judge') {
      void getOrganizerTournament(tournamentId).then(data => { if (active) setDetail(data); }).catch(() => {});
    }
    return () => { active = false; };
  }, [tournamentId, application?.role]);

  if (!application) {
    return (
      <Screen>
        <ScreenHeader code="O2a" title="Карточка участника" />
        <Note variant="err">Заявка не найдена.</Note>
        <div className={styles.actions}>
          <Button variant="soft" to="/organizer" arrowLeft>
            К соревнованиям
          </Button>
        </div>
      </Screen>
    );
  }

  const { form } = application;
  const second = application.role === 'second' ? application : organizerEntries.find(entry =>
    entry.tournamentId === application.tournamentId && entry.userId === application.userId &&
    entry.role === 'second' && entry.status !== 'withdrawn' && entry.status !== 'rejected');
  const judgeSlots = (tournament?.allAvailabilityBlocks ?? tournament?.availabilityBlocks ?? [])
    .filter(slot => application.availabilityBlockIds.includes(slot.id));
  const fields: [string, string | undefined][] = [
    ['Фамилия', form.lastName], ['Имя', form.firstName], ['Страна', form.country],
    ['Город', form.city], ['Школа / клуб', form.club], ['Должность', form.position],
    ['Компания', form.company], ['Как представить участникам', form.displayName],
    ['Email', application.email], ['Телефон', form.phone], ['Telegram', form.telegram], ['VK', form.vk],
  ];

  const reviewScores = application.judgeScores;
  const hasReviewScores = Boolean(reviewScores && Object.keys(reviewScores).length);
  const judgeData =
    !hasReviewScores && application?.role === 'judge' && application.publicId
      ? judgeScoresFor(application.publicId)
      : undefined;

  const displayName = application.publicId ?? `${application.form.lastName} ${application.form.firstName}`.trim();

  const scoreRows: ScoreRow[] | null =
    judgeData
      ? (['ОС', 'КС'] as const).map((expert, idx) => ({
          expert,
          c1: String(judgeData.scores.c1?.[idx] ?? '—'),
          c2: String(judgeData.scores.c2?.[idx] ?? '—'),
          c3: String(judgeData.scores.c3?.[idx] ?? '—'),
          express: String(judgeData.hardNegotiations?.[idx] ?? '—'),
        }))
      : null;

  const scoreColumns: ReadonlyArray<DataTableColumn<ScoreRow>> | null = scoreRows
    ? [
        { key: 'expert', title: 'Оценки экспертов', width: 200, render: (r) => r.expert },
        ...(tournament?.format === 'express' ? [] : COLLEGE_ORDER).map((cid) => ({
          key: cid,
          title: COLLEGE_SHORT[cid] ?? cid,
          width: 160,
          render: (r: ScoreRow) => (cid === 'c1' ? r.c1 : cid === 'c2' ? r.c2 : r.c3),
        })),
        ...(tournament?.format === 'express' ? [{
          key: 'express', title: EXPRESS_COLUMN_TITLE, width: 220, render: (r: ScoreRow) => r.express,
        }] : []),
      ]
    : null;

  return (
    <Screen>
      <ScreenHeader code="O2a" title="Карточка участника" />

      <Card title={`${displayName} · ${ROLE_LABELS[application.role]}`}>
        {application.role === 'judge'
          ? <p className={styles.secondary}>{STATUS_LABELS[application.status]}</p>
          : <Chip variant={STATUS_VARIANTS[application.status]}>{STATUS_LABELS[application.status]}</Chip>}
      </Card>

      <Card title="Анкета и контакты">
        <dl className={styles.profile}>
          {fields.filter(([, value]) => value?.trim()).map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {hasReviewScores && reviewScores && (
        <Card title="Учебные оценки для распределения">
          <dl className={styles.profile}>
            {([['hiring', 'c1'], ['sending', 'c2'], ['ownership', 'c3']] as const).map(([key, college]) => (
              <div key={key}><dt>{COLLEGE_SHORT[college]}</dt><dd>{reviewScores[key]}</dd></div>
            ))}
          </dl>
        </Card>
      )}

      {judgeData && scoreColumns && scoreRows && (
        <DataTable columns={scoreColumns} rows={scoreRows} rowKey={(r) => r.expert} caption="Оценки экспертов" />
      )}

      {application.role === 'judge' && (
        judgeSlots.length > 0
          ? <JudgeSchedule title="Доступность" slots={judgeSlots} />
          : <Card title="Доступность"><p className={styles.secondary}>Нет данных о выбранных временных слотах.</p></Card>
      )}

      {second && second.secondingPlayerIds.length > 0 && (
        <Card title="Связи: секундирует">
          {advisedPlayerNames(second, organizerEntries).map((name, index) => (
            <p key={second.secondingPlayerIds[index]} className={styles.main}>
              {name}
            </p>
          ))}
        </Card>
      )}

      {application.role === 'player' && application.partnerId && (
        <Card title="Связи: напарник">
          <p className={styles.main}>{application.partnerId}</p>
        </Card>
      )}

      <Card title="История">
        <p className={styles.secondary}>
          {application.history.map((h, i) => (
            <span key={i}>
              {h.time} {h.text}
              {i < application.history.length - 1 ? ' · ' : ''}
            </span>
          ))}
        </p>
      </Card>

      {application.id.startsWith('usn-') && <Note variant="info">Статус этой заявки меняется в USN.</Note>}
      {application.status === 'received' && !application.id.startsWith('usn-') && <div className={styles.actions}>
        <Button variant="greenSoft" onClick={() => void setEntryStatus(application.id, 'confirmed')}>
          Подтвердить
        </Button>
        <Button variant="dangerSoft" onClick={() => void setEntryStatus(application.id, 'rejected')}>
          Отклонить
        </Button>
      </div>}

      <div className={styles.actions}>
        <Button variant="outline" to={`/organizer/competitions/${application.tournamentId}/entries`} arrowLeft>
          К заявкам
        </Button>
      </div>
    </Screen>
  );
}
