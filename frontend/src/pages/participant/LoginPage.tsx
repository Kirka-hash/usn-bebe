import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Screen, ScreenHeader } from '@/components/ui/Screen';
import { Button } from '@/components/ui/Button';
import { Note } from '@/components/ui/Note';
import { Field } from '@/components/ui/Field';
import { useApp } from '@/state/AppContext';
import * as api from '@/services/api';
import styles from './LoginPage.module.css';

const EMAIL_RE = /^[a-z0-9.!#$%&'*+/=?^_`{|}~\-]+@[a-z0-9.-]+\.[a-z0-9-]+$/i;

/**
 * U2 · Вход / регистрация на платформе.
 * Вход по почте и одноразовому коду.
 * После входа возвращаем на турнир, с которого пришёл пользователь (?next=).
 */
export function LoginPage() {
  const navigate = useNavigate();
  const { login, loginDemo, tournaments } = useApp();
  const review = import.meta.env.VITE_ENABLE_DEMO_LOGIN === '1' && tournaments.some(t => t.reviewDemo);
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [codeSent, setCodeSent] = useState(false);
  const [channel, setChannel] = useState<'email' | 'log'>('email');
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  async function handleRequestCode() {
    if (!EMAIL_RE.test(email.trim())) { setFieldErrors({ email: 'Введите корректный email' }); return; }
    setSubmitting(true); setFormError(null); setFieldErrors({});
    try { const response = await api.requestCode(email.trim()); setChannel(response.channel); setCodeSent(true); }
    catch (err) { setFormError(err instanceof Error ? err.message : 'Не удалось отправить код'); }
    finally { setSubmitting(false); }
  }

  function afterLogin() {
    const next = new URLSearchParams(window.location.search).get('next');
    navigate(next?.startsWith('/') && !next.startsWith('//') ? next : '/my-tournaments', { replace: true });
  }

  async function handleDemo(kind: 'player' | 'judge') {
    setSubmitting(true);
    setFormError(null);
    try {
      await loginDemo(kind);
      afterLogin();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Не удалось войти в деморежим');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit() {
    const errors: Record<string, string> = {};
    if (!EMAIL_RE.test(email.trim())) errors.email = 'Введите корректный email';
    if (!code.trim()) errors.code = 'Введите код из письма';
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setSubmitting(true);
    setFormError(null);
    try {
      await login(email.trim(), code.trim());
      afterLogin();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Не удалось войти');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Screen>
      <ScreenHeader code="U2" title="Вход / регистрация на платформе" />

      {review && <div className={styles.actions}>
        <Button disabled={submitting} onClick={() => void handleDemo('player')}>Войти без кода · игрок</Button>
        <Button variant="soft" disabled={submitting} onClick={() => void handleDemo('judge')}>Войти без кода · судья</Button>
      </div>}

      <Field
        label="Email"
        name="email"
        type="email"
        autoComplete="email"
        mark
        placeholder="name@mail.ru"
        value={email}
        disabled={submitting}
        onChange={(value) => { setEmail(value); setCodeSent(false); setCode(''); setFormError(null); }}
        error={fieldErrors.email}
      />
      {!codeSent ? (
        <Button onClick={handleRequestCode} disabled={submitting}>Отправить код на почту</Button>
      ) : (
        <>
          <Note variant="info">{channel === 'log' ? 'Локальный режим. Код доступен в журнале бэкенда.' : 'Код отправлен на ' + email.trim() + '. Действует 10 минут.'}</Note>
          <Field label="Код из письма" name="code" autoComplete="one-time-code" mark
            value={code} onChange={setCode} error={fieldErrors.code} />
          <div className={styles.actions}>
            <Button onClick={handleSubmit} disabled={submitting} arrow>
              {submitting ? 'Проверяем…' : 'Войти'}
            </Button>
            <Button variant="soft" onClick={handleRequestCode} disabled={submitting}>Отправить код повторно</Button>
          </div>
        </>
      )}

      {formError && <Note variant="err">{formError}</Note>}
      <p className={styles.or}>
        Нет доступа к почте?{' '}
        <Link to="/" className={styles.link}>
          Вернуться к турнирам
        </Link>
      </p>
    </Screen>
  );
}
