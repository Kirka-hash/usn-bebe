import type { Application } from '@/types';

export function participantName(application: Application): string {
  const { lastName, firstName, displayName } = application.form;
  return [lastName, firstName].filter(Boolean).join(' ').trim() || displayName?.trim() || application.publicId || 'Имя не указано';
}

export function advisedPlayerNames(application: Application, entries: readonly Application[]): string[] {
  return application.secondingPlayerIds.map(id => {
    const player = entries.find(entry =>
      entry.tournamentId === application.tournamentId && entry.role === 'player' && entry.userId === id);
    return player ? participantName(player) : 'Имя игрока недоступно';
  });
}
