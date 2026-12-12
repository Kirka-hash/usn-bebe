import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { Application, ApplicationForm, Profile, Tournament } from '@/types';
import * as api from '@/services/api';
import type { OrganizerAuth } from '@/services/api';

interface AppState {
  ready: boolean;
  profile: Profile | null;
  applications: Application[];
  /** Демо-заявки других участников для организаторских экранов */
  organizerEntries: Application[];
  /** Все турниры: демо-сид + созданные организатором */
  tournaments: Tournament[];
  /** Демо-сессия организатора (null — организатор не вошёл) */
  organizerAuth: OrganizerAuth | null;
  login: (email: string, code: string) => Promise<Profile>;
  loginDemo: (kind: 'player' | 'judge') => Promise<void>;
  logout: () => Promise<void>;
  updateProfile: (patch: Partial<ApplicationForm>) => Promise<Profile>;
  addApplication: (application: Application) => void;
  updateApplication: (application: Application) => void;
  setEntryStatus: (applicationId: string, status: Application['status']) => Promise<void>;
  organizerLogin: (email: string, password: string) => Promise<OrganizerAuth>;
  organizerLogout: () => void;
  refresh: () => Promise<void>;
}

const AppContext = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [applications, setApplications] = useState<Application[]>([]);
  const [organizerEntries, setOrganizerEntries] = useState<Application[]>([]);
  const [tournaments, setTournaments] = useState<Tournament[]>([]);
  const [organizerAuth, setOrganizerAuth] = useState<OrganizerAuth | null>(null);

  const refresh = useCallback(async () => {
    setLoadError(null);
    const [p, org] = await Promise.all([
      api.getProfile(),
      api.getOrganizerAuth(),
    ]);
    const [apps, entries, ts] = await Promise.all([
      api.getApplications(),
      org ? api.getOrganizerApplications() : Promise.resolve([]),
      org ? api.getOrganizerTournaments() : api.getTournaments(),
    ]);
    setProfile(p); setApplications(apps); setOrganizerEntries(entries);
    setTournaments(ts); setOrganizerAuth(org);
  }, []);

  useEffect(() => {
    void refresh().catch(err => setLoadError(err instanceof Error ? err.message : 'Не удалось загрузить данные'))
      .finally(() => setReady(true));
  }, [refresh]);

  const login = useCallback(async (email: string, code: string) => {
    const p = await api.login(email, code);
    setProfile(p);
    setApplications(await api.getApplications());
    return p;
  }, []);

  const loginDemo = useCallback(async (kind: 'player' | 'judge') => {
    const demoProfile = await api.loginDemo(kind);
    setProfile(demoProfile);
    setApplications([]);
  }, []);

  const logout = useCallback(async () => {
    try { await api.logout(); }
    finally { setProfile(null); setApplications([]); }
  }, []);

  const updateProfile = useCallback(async (patch: Partial<ApplicationForm>) => {
    const p = await api.saveProfile(patch);
    setProfile(p);
    return p;
  }, []);

  const addApplication = useCallback((application: Application) => {
    setApplications((prev) => [...prev.filter((a) => a.id !== application.id), application]);
    setOrganizerEntries((prev) => organizerAuth ? [...prev.filter((a) => a.id !== application.id), application] : prev);
  }, [organizerAuth]);

  const updateApplication = useCallback((application: Application) => {
    setApplications((prev) => prev.map((a) => (a.id === application.id ? application : a)));
    setOrganizerEntries((prev) => prev.map((a) => (a.id === application.id ? application : a)));
  }, []);

  const setEntryStatus = useCallback(async (applicationId: string, status: Application['status']) => {
    const updated = await api.setEntryStatus(applicationId, status);
    setOrganizerEntries((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    setApplications((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
  }, []);

  const organizerLogin = useCallback(async (email: string, password: string) => {
    const auth = await api.organizerLogin(email, password);
    const [entries, ts] = await Promise.all([api.getOrganizerApplications(), api.getOrganizerTournaments()]);
    setOrganizerEntries(entries);
    setTournaments(ts);
    setOrganizerAuth(auth);
    return auth;
  }, []);

  const organizerLogout = useCallback(() => {
    void api.organizerLogout().catch(() => {});
    setOrganizerEntries([]);
    setOrganizerAuth(null);
    void api.getTournaments().then(setTournaments).catch(() => {});
  }, []);

  const value = useMemo<AppState>(
    () => ({
      ready,
      profile,
      applications,
      organizerEntries,
      tournaments,
      organizerAuth,
      login,
      loginDemo,
      logout,
      updateProfile,
      addApplication,
      updateApplication,
      setEntryStatus,
      organizerLogin,
      organizerLogout,
      refresh,
    }),
    [ready, profile, applications, organizerEntries, tournaments, organizerAuth, login, loginDemo, logout, updateProfile, addApplication, updateApplication, setEntryStatus, organizerLogin, organizerLogout, refresh],
  );

  // Экраны правки заявки строят начальное состояние из загруженных данных,
  // поэтому не показываем пустые формы до готовности демо-стора.
  if (!ready) {
    return (
      <div className="app-loading" role="status">
        Загрузка платформы…
      </div>
    );
  }

  if (loadError) {
    return <div className="app-loading" role="alert">
      <p>{loadError}</p>
      <button type="button" onClick={() => void refresh().catch(err => setLoadError(err instanceof Error ? err.message : 'Ошибка загрузки'))}>
        Повторить
      </button>
    </div>;
  }

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppState {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp должен вызываться внутри AppProvider');
  return ctx;
}
