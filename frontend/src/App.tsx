import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';

const API = import.meta.env.VITE_DAYMARK_URL ?? 'http://localhost:8101';

type View = 'today' | 'inbox' | 'upcoming' | 'all' | 'completed';
type Subtask = { id?: number; title: string; completed: boolean };
type Recurrence = 'none' | 'daily' | 'weekly' | 'monthly';
type Task = {
  id: number; title: string; notes: string; priority: number; start_date: string | null;
  due_date: string | null; recurrence: Recurrence; project_id: number | null; project_name: string | null;
  completed: boolean; completed_at: string | null; tags: string[]; subtasks: Subtask[];
};
type Project = { id: number; name: string; color: string };
type TagItem = { id: number; name: string };
type Account = { id: number; name: string; email: string; email_verified?: boolean; timezone?: string };
type ReminderPrefs = { enabled: boolean; time: string; timezone: string; email_configured: boolean };
type Settings = { theme: 'light' | 'dark'; density: 'comfortable' | 'compact'; startView: Exclude<View, 'completed'>; dateFormat: 'friendly' | 'numeric' };

const defaultSettings: Settings = { theme: 'light', density: 'comfortable', startView: 'today', dateFormat: 'friendly' };
const localDate = (offset = 0) => { const now = new Date(); now.setDate(now.getDate() + offset); return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10); };
const localToday = () => localDate();
const localTomorrow = () => localDate(1);
const viewItems: { id: View; label: string; icon: string }[] = [
  { id: 'today', label: 'Today', icon: '◷' },
  { id: 'inbox', label: 'Inbox', icon: '⌑' },
  { id: 'upcoming', label: 'Upcoming', icon: '▦' },
  { id: 'all', label: 'All tasks', icon: '☷' },
  { id: 'completed', label: 'Completed', icon: '✓' },
];
const priorities = ['No priority', 'Low', 'Medium', 'High', 'Urgent'];

async function api<T>(path: string, csrf: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set('Content-Type', 'application/json');
  if (init.method && init.method !== 'GET') headers.set('X-CSRF-Token', csrf);
  const response = await fetch(`${API}${path}`, { ...init, headers, credentials: 'include' });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try { const body = await response.json(); message = body.detail ?? message; } catch { /* Keep the safe fallback. */ }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function savedSettings(): Settings {
  try { return { ...defaultSettings, ...JSON.parse(localStorage.getItem('daymark-settings') ?? '{}') }; }
  catch { return defaultSettings; }
}

function dateLabel(dateValue: string | null, format: Settings['dateFormat']) {
  if (!dateValue) return '';
  const value = new Date(`${dateValue}T12:00:00`);
  if (Number.isNaN(value.getTime())) return dateValue;
  return new Intl.DateTimeFormat(undefined, format === 'friendly' ? { month: 'short', day: 'numeric' } : { month: '2-digit', day: '2-digit', year: 'numeric' }).format(value);
}

function priorityLabel(priority: number) {
  if (!priority) return '';
  return priorities[priority] ?? '';
}

function AuthScreen({ csrf, initialResetToken, onResetDone, onAuth }: { csrf: string; initialResetToken?: string; onResetDone?: () => void; onAuth: (result: { csrf_token: string; user: Account }) => void }) {
  const [mode, setMode] = useState<'login' | 'register' | 'forgot' | 'reset'>(initialResetToken ? 'reset' : 'login');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(''); setInfo('');
    const form = new FormData(event.currentTarget);
    try {
      if (mode === 'forgot') {
        const res = await api<{ detail: string }>('/api/auth/forgot-password', csrf, { method: 'POST', body: JSON.stringify({ email: String(form.get('email') ?? '') }) });
        setInfo(res.detail);
        return;
      }
      if (mode === 'reset') {
        const res = await api<{ detail: string }>('/api/auth/reset-password', csrf, { method: 'POST', body: JSON.stringify({ token: initialResetToken ?? '', password: String(form.get('password') ?? '') }) });
        onResetDone?.();
        setMode('login');
        setInfo(res.detail);
        return;
      }
      const payload: Record<string, string> = {
        email: String(form.get('email') ?? ''), password: String(form.get('password') ?? ''),
      };
      if (mode === 'register') {
        payload.name = String(form.get('name') ?? '');
        payload.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
      }
      const result = await api<{ csrf_token: string; user: Account }>(`/api/auth/${mode}`, csrf, { method: 'POST', body: JSON.stringify(payload) });
      onAuth(result);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not complete request.'); }
    finally { setBusy(false); }
  }
  const heading = mode === 'login' ? <>Welcome<br /><em>back.</em></> : mode === 'register' ? <>Make space for<br /><em>what matters.</em></> : mode === 'forgot' ? <>Reset your<br /><em>password.</em></> : <>Choose a<br /><em>new password.</em></>;
  return <main className="signin-page"><section className="signin-paper"><a className="wordmark" href="/"><span className="brand-mark">d</span> daymark</a><p className="eyebrow">YOUR PERSONAL TASK SPACE</p><h1>{heading}</h1><p className="signin-copy">{mode === 'forgot' ? 'Enter your email address and we will send you a password reset link.' : mode === 'reset' ? 'Enter a new password for your Daymark account.' : 'Sign in to keep your tasks safe and in sync wherever you use Daymark.'}</p><form className="auth-form" onSubmit={submit}>{mode === 'register' && <label className="field-label">Your name<input name="name" autoComplete="name" required maxLength={80} placeholder="Name" /></label>}{(mode === 'login' || mode === 'register' || mode === 'forgot') && <label className="field-label">Email address<input type="email" name="email" autoComplete="email" required maxLength={254} placeholder="you@example.com" /></label>}{(mode === 'login' || mode === 'register' || mode === 'reset') && <label className="field-label">{mode === 'reset' ? 'New password' : 'Password'}<input type="password" name="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} required minLength={8} maxLength={128} placeholder="At least 8 characters" /></label>}{mode === 'login' && <div className="forgot-row"><button type="button" onClick={() => { setMode('forgot'); setError(''); setInfo(''); }}>Forgot password?</button></div>}{error && <p className="inline-error" role="alert">{error}</p>}{info && <p className="inline-info" role="status">{info}</p>}<button className="primary-button signin-button" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : mode === 'register' ? 'Create account' : mode === 'forgot' ? 'Send reset link' : 'Update password'} <span>↗</span></button></form><p className="auth-switch">{mode === 'login' ? 'New to Daymark?' : 'Remembered your password?'} <button type="button" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); setInfo(''); }}>{mode === 'login' ? 'Create an account' : 'Sign in'}</button></p><p className="signin-footnote">Your tasks are private to your account.</p></section><aside className="signin-side"><span className="side-orbit orbit-1" /><span className="side-orbit orbit-2" /><span className="side-orbit orbit-3" /><div className="side-note"><span>A SMALL REMINDER</span><strong>One thing<br />at a time.</strong><i>make room for what matters</i></div></aside></main>;
}

function Daymark() {
  const [csrf, setCsrf] = useState('');
  const [account, setAccount] = useState<Account | null>(null);
  const [appLoading, setAppLoading] = useState(true);
  const [activeView, setActiveView] = useState<View>(() => savedSettings().startView);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [tags, setTags] = useState<TagItem[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [search, setSearch] = useState('');
  const [dailyDate, setDailyDate] = useState(localToday);
  const [priorityFilter, setPriorityFilter] = useState<number | ''>('');
  const [tagFilter, setTagFilter] = useState('');
  const [activeProject, setActiveProject] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [pageLoading, setPageLoading] = useState(false);
  const [notice, setNotice] = useState('');
  const [editorOpen, setEditorOpen] = useState(false);
  const [editing, setEditing] = useState<Task | null>(null);
  const [taskTagsInput, setTaskTagsInput] = useState('');
  const [subtasksDraft, setSubtasksDraft] = useState<Subtask[]>([]);
  const [subtaskTitle, setSubtaskTitle] = useState('');
  const [projectDialog, setProjectDialog] = useState(false);
  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [resetToken, setResetToken] = useState(() => new URLSearchParams(window.location.search).get('reset_token') ?? '');
  const [profileName, setProfileName] = useState('');
  const [profileTimezone, setProfileTimezone] = useState('');
  const [profileBusy, setProfileBusy] = useState(false);
  const [reminders, setReminders] = useState<ReminderPrefs>({ enabled: false, time: '08:00', timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', email_configured: false });
  const [reminderBusy, setReminderBusy] = useState(false);
  const [quickTitle, setQuickTitle] = useState('');
  const [settings, setSettings] = useState<Settings>(savedSettings);
  const quickAddRef = useRef<HTMLInputElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const flash = (message: string) => { setNotice(message); window.setTimeout(() => setNotice(''), 3200); };

  const loadLists = useCallback(async (token: string) => {
    const day = localToday();
    const [projectList, tagList, countMap] = await Promise.all([
      api<Project[]>('/api/projects', token),
      api<TagItem[]>('/api/tags', token),
      api<Record<string, number>>(`/api/tasks/counts?today=${day}`, token),
    ]);
    setProjects(projectList);
    setTags(tagList);
    setCounts(countMap);
  }, []);

  const loadTasks = useCallback(async () => {
    if (!csrf) return;
    setPageLoading(true);
    try {
      const isDailyView = activeView === 'today' && activeProject === null;
      const selectedDay = isDailyView ? dailyDate : localToday();
      const isTomorrow = isDailyView && selectedDay === localTomorrow();
      const params = new URLSearchParams({ view: isTomorrow ? 'all' : activeView, q: search });
      params.set('today', selectedDay);
      if (priorityFilter !== '') params.set('priority', String(priorityFilter));
      if (tagFilter) params.set('tag', tagFilter);
      if (activeProject !== null) params.set('project_id', String(activeProject));
      const result = await api<Task[]>(`/api/tasks?${params}`, csrf);
      setTasks(isTomorrow ? result.filter(task => task.start_date === selectedDay || task.due_date === selectedDay) : result);
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not load tasks.'); }
    finally { setPageLoading(false); }
  }, [activeView, activeProject, csrf, dailyDate, priorityFilter, search, tagFilter]);

  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    const verifyToken = query.get('verify_token');
    api<{ csrf_token: string; user: Account | null }>('/api/me', '')
      .then(async result => {
        setCsrf(result.csrf_token);
        if (verifyToken) {
          try {
            const verified = await api<{ verified: boolean; user: Account }>('/api/auth/verify-email/confirm', result.csrf_token, {
              method: 'POST', body: JSON.stringify({ token: verifyToken }),
            });
            if (result.user) result.user = verified.user;
            flash('Email address verified.');
          } catch (error) { flash(error instanceof Error ? error.message : 'Could not verify email.'); }
          window.history.replaceState({}, '', '/app');
        }
        if (result.user) {
          setAccount(result.user);
          setProfileName(result.user.name);
          setProfileTimezone(result.user.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC');
          await loadLists(result.csrf_token);
        }
      })
      .catch(error => flash(error instanceof Error ? error.message : 'Could not connect to Daymark.'))
      .finally(() => setAppLoading(false));
  }, [loadLists]);

  useEffect(() => {
    if (!settingsOpen || !csrf || !account) return;
    api<ReminderPrefs>('/api/reminders', csrf).then(setReminders).catch(error => flash(error instanceof Error ? error.message : 'Could not load reminders.'));
  }, [settingsOpen, csrf, account]);

  useEffect(() => { void loadTasks(); }, [loadTasks]);
  useEffect(() => {
    document.documentElement.dataset.theme = settings.theme;
    document.documentElement.dataset.density = settings.density;
    localStorage.setItem('daymark-settings', JSON.stringify(settings));
  }, [settings]);

  useEffect(() => {
    function shortcuts(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const typing = !!target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable);
      if ((event.key.toLowerCase() === 'n' && !typing && !event.metaKey && !event.ctrlKey) || (event.key.toLowerCase() === 'n' && event.altKey)) {
        event.preventDefault(); quickAddRef.current?.focus();
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); searchRef.current?.focus(); }
      if (event.key === 'Escape') { setEditorOpen(false); setProjectDialog(false); setSettingsOpen(false); }
    }
    window.addEventListener('keydown', shortcuts);
    return () => window.removeEventListener('keydown', shortcuts);
  }, []);

  const viewTitle = activeProject !== null ? projects.find(project => project.id === activeProject)?.name ?? 'Project' : activeView === 'today' && dailyDate === localTomorrow() ? 'Tomorrow' : viewItems.find(view => view.id === activeView)?.label ?? 'Today';
  const subtitle = useMemo(() => {
    if (activeProject !== null) return 'A little progress adds up.';
    if (activeView === 'today') return new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'long', day: 'numeric' }).format(new Date(`${dailyDate}T12:00:00`));
    if (activeView === 'inbox') return 'A quiet place to collect things before you plan them.';
    if (activeView === 'upcoming') return 'See what is waiting around the corner.';
    if (activeView === 'completed') return 'Look at everything you have already moved forward.';
    return 'Everything you are carrying, in one place.';
  }, [activeProject, activeView, dailyDate]);

  async function refresh(token = csrf) {
    if (!token) return;
    await Promise.all([loadTasks(), loadLists(token)]);
  }

  async function quickAdd(event: FormEvent) {
    event.preventDefault();
    if (!quickTitle.trim()) return;
    const addToDailyList = activeView === 'today' && activeProject === null;
    setBusy(true);
    try {
      await api<Task>('/api/tasks', csrf, { method: 'POST', body: JSON.stringify({ title: quickTitle.trim(), ...(addToDailyList ? { due_date: dailyDate } : {}) }) });
      setQuickTitle('');
      await refresh();
      flash(addToDailyList ? `Added to ${dailyDate === localToday() ? 'today' : 'tomorrow'}’s list.` : 'Task added to your inbox.');
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not add task.'); }
    finally { setBusy(false); }
  }

  async function saveTask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = {
      title: String(form.get('title') ?? '').trim(), notes: String(form.get('notes') ?? '').trim(),
      priority: Number(form.get('priority') ?? 0), start_date: String(form.get('start_date') ?? '') || null,
      due_date: String(form.get('due_date') ?? '') || null,
      recurrence: String(form.get('recurrence') ?? 'none'),
      project_id: String(form.get('project_id') ?? '') ? Number(form.get('project_id')) : null,
      tags: String(form.get('tags') ?? '').split(',').map(tag => tag.trim()).filter(Boolean),
      subtasks: subtasksDraft.map(item => ({ title: item.title.trim(), completed: item.completed })).filter(item => item.title),
    };
    setBusy(true);
    try {
      if (editing) await api<Task>(`/api/tasks/${editing.id}`, csrf, { method: 'PATCH', body: JSON.stringify(payload) });
      else await api<Task>('/api/tasks', csrf, { method: 'POST', body: JSON.stringify(payload) });
      setEditorOpen(false); setEditing(null); await refresh(); flash(editing ? 'Task updated.' : 'Task created.');
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not save the task.'); }
    finally { setBusy(false); }
  }

  async function toggleTask(task: Task) {
    try {
      await api<Task>(`/api/tasks/${task.id}`, csrf, { method: 'PATCH', body: JSON.stringify({ completed: !task.completed }) });
      await refresh();
      flash(task.completed ? 'Task reopened.' : task.recurrence !== 'none' ? 'Task completed. Next occurrence scheduled.' : 'Task completed.');
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not update the task.'); }
  }

  async function deleteTask(task: Task) {
    if (!window.confirm(`Delete “${task.title}”? This cannot be undone.`)) return;
    try { await api<void>(`/api/tasks/${task.id}`, csrf, { method: 'DELETE' }); await refresh(); flash('Task deleted.'); }
    catch (error) { flash(error instanceof Error ? error.message : 'Could not delete the task.'); }
  }

  async function saveProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const name = String(form.get('name') ?? '').trim();
    const color = String(form.get('color') ?? 'sage');
    if (!name) return;
    try {
      if (editingProject) {
        await api<Project>(`/api/projects/${editingProject.id}`, csrf, { method: 'PATCH', body: JSON.stringify({ name, color }) });
        flash(`Project “${name}” updated.`);
      } else {
        await api<Project>('/api/projects', csrf, { method: 'POST', body: JSON.stringify({ name, color }) });
        flash(`Project “${name}” created.`);
      }
      setProjectDialog(false); setEditingProject(null); await refresh();
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not save project.'); }
  }

  async function deleteProject(project: Project) {
    if (!window.confirm(`Delete project “${project.name}”? Tasks in this project will stay in your list.`)) return;
    try {
      await api<void>(`/api/projects/${project.id}`, csrf, { method: 'DELETE' });
      if (activeProject === project.id) setActiveProject(null);
      setProjectDialog(false); setEditingProject(null); await refresh(); flash('Project deleted.');
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not delete project.'); }
  }

  function openTaskEditor(task: Task | null) {
    setEditing(task);
    setTaskTagsInput(task?.tags.join(', ') ?? '');
    setSubtasksDraft(task?.subtasks.map(item => ({ ...item })) ?? []);
    setSubtaskTitle('');
    setEditorOpen(true);
  }

  function addSubtaskDraft() {
    const title = subtaskTitle.trim();
    if (!title) return;
    setSubtasksDraft(prev => [...prev, { title, completed: false }]);
    setSubtaskTitle('');
  }

  function toggleTagInInput(tagName: string) {
    const current = taskTagsInput.split(',').map(item => item.trim().replace(/^#/, '')).filter(Boolean);
    const exists = current.includes(tagName);
    const next = exists ? current.filter(item => item !== tagName) : [...current, tagName];
    setTaskTagsInput(next.join(', '));
  }

  if (appLoading) return <div className="auth-state"><span className="brand-mark">d</span><p>Getting Daymark ready…</p></div>;
  if (!account || resetToken) return <AuthScreen csrf={csrf} initialResetToken={resetToken} onResetDone={() => { setResetToken(''); window.history.replaceState({}, '', '/app'); }} onAuth={async result => { setCsrf(result.csrf_token); setAccount(result.user); setProfileName(result.user.name); setProfileTimezone(result.user.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'); await loadLists(result.csrf_token); }} />;

  async function signOut() {
    try { await api<void>('/api/auth/logout', csrf, { method: 'POST' }); setAccount(null); setTasks([]); setProjects([]); }
    catch (error) { flash(error instanceof Error ? error.message : 'Could not sign out.'); }
  }

  const closeMobileNav = () => document.body.classList.remove('nav-open');

  async function saveReminders(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setReminderBusy(true);
    try {
      const result = await api<ReminderPrefs>('/api/reminders', csrf, { method: 'PUT', body: JSON.stringify(reminders) });
      setReminders(result); flash(result.enabled && !result.email_configured ? 'Saved. Email delivery needs to be configured before deployment.' : 'Reminder preferences saved.');
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not save reminders.'); }
    finally { setReminderBusy(false); }
  }

  async function sendReminderNow() {
    setReminderBusy(true);
    try {
      const result = await api<{ sent: boolean; count: number; detail: string }>('/api/reminders/send-now', csrf, { method: 'POST' });
      flash(result.detail);
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not send reminder email.'); }
    finally { setReminderBusy(false); }
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setProfileBusy(true);
    try {
      const updated = await api<Account>('/api/me', csrf, { method: 'PATCH', body: JSON.stringify({ name: profileName, timezone: profileTimezone }) });
      setAccount(updated);
      setReminders(prev => ({ ...prev, timezone: updated.timezone || prev.timezone }));
      flash('Profile updated.');
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not update profile.'); }
    finally { setProfileBusy(false); }
  }

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setProfileBusy(true);
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    try {
      await api<void>('/api/auth/change-password', csrf, {
        method: 'POST',
        body: JSON.stringify({ current_password: String(form.get('current_password') ?? ''), new_password: String(form.get('new_password') ?? '') }),
      });
      formEl.reset();
      flash('Password updated.');
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not update password.'); }
    finally { setProfileBusy(false); }
  }

  async function resendVerification() {
    setProfileBusy(true);
    try {
      const res = await api<{ detail: string }>('/api/auth/verify-email/send', csrf, { method: 'POST' });
      flash(res.detail);
    } catch (error) { flash(error instanceof Error ? error.message : 'Could not send verification email.'); }
    finally { setProfileBusy(false); }
  }

  return (
    <div className="daymark-app">
      <div className="sidebar-backdrop" aria-hidden="true" onClick={closeMobileNav} />
      <aside className="sidebar">
        <div className="sidebar-top"><a className="wordmark" href="/app"><span className="brand-mark">d</span> daymark</a><button className="icon-button mobile-close" aria-label="Close navigation" onClick={closeMobileNav}>×</button></div>
        <button className="new-task-button" onClick={() => { closeMobileNav(); openTaskEditor(null); }}><span>＋</span> New task <kbd>N</kbd></button>
        <div className="nav-label">YOUR SPACE</div>
        <nav className="main-nav" aria-label="Task views">
          {viewItems.map(item => <button key={item.id} className={`nav-item ${activeProject === null && activeView === item.id ? 'selected' : ''}`} onClick={() => { closeMobileNav(); setActiveProject(null); setActiveView(item.id); }}><span className="nav-icon">{item.icon}</span><span>{item.label}</span><span className="nav-count">{counts[item.id] ?? 0}</span></button>)}
        </nav>
        <div className="project-heading"><span>PROJECTS</span><button className="tiny-icon-button" aria-label="Add project" onClick={() => { closeMobileNav(); setEditingProject(null); setProjectDialog(true); }}>＋</button></div>
        <nav className="project-nav" aria-label="Projects">
          {projects.map(project => <div key={project.id} className="project-row"><button className={`nav-item project-item ${activeProject === project.id ? 'selected' : ''}`} onClick={() => { closeMobileNav(); setActiveProject(project.id); setActiveView('all'); }}><span className={`project-dot color-${project.color}`} /><span className="project-name">{project.name}</span></button><button className="project-edit-btn" aria-label={`Edit ${project.name}`} title={`Edit ${project.name}`} onClick={() => { closeMobileNav(); setEditingProject(project); setProjectDialog(true); }}>✎</button></div>)}
          {!projects.length && <p className="sidebar-hint">Your projects will appear here.</p>}
        </nav>
        <div className="sidebar-bottom"><button className="nav-item settings-link" onClick={() => { closeMobileNav(); setSettingsOpen(true); }}><span className="nav-icon">⚙</span><span>Preferences</span></button><div className="user-chip"><div className="avatar">{account.name.slice(0, 1).toUpperCase()}</div><div className="user-meta"><strong>{account.name}</strong><span>{account.email}</span></div><button className="logout-icon" aria-label="Sign out" title="Sign out" onClick={() => void signOut()}>↗</button></div></div>
      </aside>

      <main className="main-panel">
        <header className="app-header"><button className="icon-button mobile-menu" aria-label="Open navigation" onClick={() => document.body.classList.add('nav-open')}>☰</button><div className="breadcrumb"><span>MY DAYMARK</span><b>/</b><strong>{viewTitle}</strong></div><div className="header-actions"><label className="search-box"><span>⌕</span><input ref={searchRef} aria-label="Search tasks" placeholder="Search tasks…" value={search} onChange={event => setSearch(event.target.value)} /><kbd>⌘ K</kbd></label><button className="icon-button settings-mobile" aria-label="Preferences" onClick={() => setSettingsOpen(true)}>⚙</button></div></header>
        <section className="content-area">
          <div className="view-heading"><div><p className="view-eyebrow">{activeView === 'today' && activeProject === null ? 'A FRESH PAGE' : 'YOUR TASKS'}</p><h1>{viewTitle}<span className="title-count">{tasks.length}</span></h1><p className="view-subtitle">{subtitle}</p></div><button className="primary-button add-task-top" onClick={() => openTaskEditor(null)}>＋ <span>Add task</span></button></div>
          {activeView === 'today' && activeProject === null ? <div className="daily-todo-panel"><div className="daily-todo-heading"><span className="daily-todo-check">✓</span><div><h2>{dailyDate === localToday() ? 'Today’s to-dos' : 'Tomorrow’s to-dos'}</h2><p>Write down anything you want to get done {dailyDate === localToday() ? 'today' : 'tomorrow'}.</p></div><div className="daily-day-switch" role="group" aria-label="Choose which day to plan"><button type="button" className={dailyDate === localToday() ? 'selected' : ''} aria-pressed={dailyDate === localToday()} onClick={() => setDailyDate(localToday())}>Today</button><button type="button" className={dailyDate === localTomorrow() ? 'selected' : ''} aria-pressed={dailyDate === localTomorrow()} onClick={() => setDailyDate(localTomorrow())}>Tomorrow</button></div></div><form className="quick-add" onSubmit={quickAdd}><span className="quick-plus">＋</span><input ref={quickAddRef} value={quickTitle} onChange={event => setQuickTitle(event.target.value)} placeholder={`What do you want to get done ${dailyDate === localToday() ? 'today' : 'tomorrow'}?`} aria-label={`Add a todo for ${dailyDate === localToday() ? 'today' : 'tomorrow'}`} /><button disabled={busy || !quickTitle.trim()} type="submit">Add to {dailyDate === localToday() ? 'today' : 'tomorrow'} <span>↵</span></button></form></div> : <form className="quick-add" onSubmit={quickAdd}><span className="quick-plus">＋</span><input ref={quickAddRef} value={quickTitle} onChange={event => setQuickTitle(event.target.value)} placeholder="Add a task to your inbox…" aria-label="Quick add task" /><button disabled={busy || !quickTitle.trim()} type="submit">Add task <span>↵</span></button></form>}
          <div className="list-toolbar"><div className="list-context"><span className="context-dot" /> {activeView === 'completed' ? 'A record of your progress' : 'Keep it simple. Start anywhere.'}</div><div className="filters"><label className="filter-select"><span>Priority</span><select aria-label="Filter by priority" value={priorityFilter} onChange={event => setPriorityFilter(event.target.value === '' ? '' : Number(event.target.value))}><option value="">Any</option>{priorities.slice(1).map((label, index) => <option key={label} value={index + 1}>{label}</option>)}</select></label><label className="filter-select"><span>Tag</span><select aria-label="Filter by tag" value={tagFilter} onChange={event => setTagFilter(event.target.value)}><option value="">Any</option>{tags.map(tag => <option key={tag.id} value={tag.name}>#{tag.name}</option>)}</select></label><button className={`filter-clear ${priorityFilter !== '' || tagFilter !== '' ? 'visible' : ''}`} onClick={() => { setPriorityFilter(''); setTagFilter(''); }}>Clear</button></div></div>
          <div className="task-list" aria-live="polite">
            {pageLoading ? <div className="list-state"><span className="loader" />Gathering your tasks…</div> : tasks.length ? tasks.map(task => <article className={`task-row ${task.completed ? 'is-complete' : ''}`} key={task.id}>
              <button className={`task-check ${task.completed ? 'checked' : ''}`} aria-label={task.completed ? `Reopen ${task.title}` : `Complete ${task.title}`} onClick={() => void toggleTask(task)}>{task.completed ? '✓' : ''}</button>
              <button className="task-main" onClick={() => openTaskEditor(task)}><span className="task-title">{task.title}</span>{task.notes && <span className="task-notes">{task.notes}</span>}<span className="task-meta">{task.project_name && <span className="meta-project">{task.project_name}</span>}{task.due_date && <span className={`meta-date ${task.due_date < localToday() && !task.completed ? 'overdue' : ''}`}>◷ {dateLabel(task.due_date, settings.dateFormat)}</span>}{task.recurrence !== 'none' && <span className="meta-repeat">↻ {task.recurrence}</span>}{task.subtasks.length > 0 && <span className="meta-subtasks">☑ {task.subtasks.filter(s => s.completed).length}/{task.subtasks.length}</span>}{task.tags.map(tag => <span className="tag-chip" key={tag}>#{tag}</span>)}</span></button>
              <span className={`priority-mark priority-${task.priority}`} title={priorityLabel(task.priority)}>{task.priority ? `P${task.priority}` : ''}</span><button className="row-more" aria-label={`More options for ${task.title}`} onClick={() => openTaskEditor(task)}>···</button>
            </article>) : <div className="empty-state"><div className="empty-illustration"><span className="empty-sun" /><span className="empty-page">✓</span><span className="empty-leaf">⌁</span></div><h2>{search || priorityFilter !== '' || tagFilter !== '' ? 'No tasks match that view.' : activeView === 'completed' ? 'Your next little win is waiting.' : activeView === 'today' ? 'A little room to breathe.' : activeView === 'inbox' ? 'Your inbox is clear.' : 'Nothing planned here yet.'}</h2><p>{search || priorityFilter !== '' || tagFilter !== '' ? 'Try changing your search or clearing the filters.' : 'Add a task above. You can decide when and where it belongs later.'}</p>{!search && <button className="text-button" onClick={() => openTaskEditor(null)}>Create a task <span>↗</span></button>}</div>}
          </div>
          <div className="list-endnote"><span>✳</span> Your pace is a good pace.</div>
        </section>
      </main>

      <button className="mobile-fab" aria-label="New task" onClick={() => openTaskEditor(null)}>＋</button>

      {notice && <div className="toast" role="status">{notice}</div>}

      {editorOpen && <div className="modal-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) { setEditorOpen(false); setEditing(null); } }}><section className="task-modal" role="dialog" aria-modal="true" aria-labelledby="task-dialog-title"><header><div><p className="modal-kicker">MAKE IT ACTIONABLE</p><h2 id="task-dialog-title">{editing ? 'Edit task' : 'A new task'}</h2></div><button className="icon-button" aria-label="Close dialog" onClick={() => { setEditorOpen(false); setEditing(null); }}>×</button></header><form key={editing?.id ?? 'new-task'} onSubmit={saveTask}><label className="field-label">Task title<input autoFocus name="title" required maxLength={200} defaultValue={editing?.title ?? ''} placeholder="What would you like to get done?" /></label><label className="field-label">A few details <span>OPTIONAL</span><textarea name="notes" maxLength={5000} defaultValue={editing?.notes ?? ''} placeholder="Add a note to help future you…" rows={3} /></label><div className="field-grid"><label className="field-label">Start date<input type="date" name="start_date" defaultValue={editing?.start_date ?? ''} /></label><label className="field-label">Due date<input type="date" name="due_date" defaultValue={editing?.due_date ?? ''} /></label><label className="field-label">Priority<select name="priority" defaultValue={editing?.priority ?? 0}>{priorities.map((label, index) => <option key={label} value={index}>{label}</option>)}</select></label><label className="field-label">Project<select name="project_id" defaultValue={editing?.project_id ?? ''}><option value="">No project yet</option>{projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label></div><label className="field-label">Repeat<select name="recurrence" defaultValue={editing?.recurrence ?? 'none'}><option value="none">Does not repeat</option><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label><div className="subtasks-box"><span className="subtasks-label">Checklist <span>{subtasksDraft.length} STEPS</span></span>{subtasksDraft.map((step, index) => <div key={index} className="subtask-row"><input type="checkbox" checked={step.completed} aria-label={`Toggle ${step.title}`} onChange={() => setSubtasksDraft(prev => prev.map((item, idx) => idx === index ? { ...item, completed: !item.completed } : item))} /><span className={step.completed ? 'done' : ''}>{step.title}</span><button type="button" className="icon-button" aria-label={`Remove ${step.title}`} onClick={() => setSubtasksDraft(prev => prev.filter((_, idx) => idx !== index))}>×</button></div>)}<div className="subtask-add"><input value={subtaskTitle} onChange={event => setSubtaskTitle(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); addSubtaskDraft(); } }} placeholder="Add a checklist step…" maxLength={200} /><button type="button" className="quiet-button" onClick={addSubtaskDraft}>Add</button></div></div><label className="field-label">Tags <span>SEPARATE WITH COMMAS</span><input name="tags" value={taskTagsInput} onChange={event => setTaskTagsInput(event.target.value)} placeholder="work, home, someday" /></label>{tags.length > 0 && <div className="tag-picker" aria-label="Existing tags">{tags.map(tag => { const selected = taskTagsInput.split(',').map(item => item.trim().replace(/^#/, '')).includes(tag.name); return <button type="button" key={tag.id} className={`tag-pick ${selected ? 'selected' : ''}`} onClick={() => toggleTagInInput(tag.name)}>#{tag.name}</button>; })}</div>}<footer><div>{editing && <button className="delete-button" type="button" onClick={() => { void deleteTask(editing); setEditorOpen(false); }}>Delete task</button>}</div><div className="modal-actions"><button type="button" className="quiet-button" onClick={() => { setEditorOpen(false); setEditing(null); }}>Cancel</button><button type="submit" className="primary-button" disabled={busy}>{busy ? 'Saving…' : editing ? 'Save changes' : 'Create task'}</button></div></footer></form></section></div>}

      {projectDialog && <div className="modal-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) { setProjectDialog(false); setEditingProject(null); } }}><section className="task-modal small-modal" role="dialog" aria-modal="true" aria-labelledby="project-dialog-title"><header><div><p className="modal-kicker">MAKE SPACE FOR A BIGGER GOAL</p><h2 id="project-dialog-title">{editingProject ? 'Edit project' : 'New project'}</h2></div><button className="icon-button" aria-label="Close dialog" onClick={() => { setProjectDialog(false); setEditingProject(null); }}>×</button></header><form key={editingProject?.id ?? 'new'} onSubmit={saveProject}><label className="field-label">Project name<input name="name" autoFocus required maxLength={80} defaultValue={editingProject?.name ?? ''} placeholder="e.g. Spring semester" /></label><label className="field-label">Project color<select name="color" defaultValue={editingProject?.color ?? 'sage'}><option value="sage">Sage</option><option value="blue">Blue</option><option value="amber">Amber</option><option value="rose">Rose</option><option value="slate">Slate</option></select></label><footer><div>{editingProject && <button type="button" className="delete-button" onClick={() => void deleteProject(editingProject)}>Delete project</button>}</div><div className="modal-actions"><button type="button" className="quiet-button" onClick={() => { setProjectDialog(false); setEditingProject(null); }}>Cancel</button><button type="submit" className="primary-button">{editingProject ? 'Save project' : 'Create project'}</button></div></footer></form></section></div>}

      {settingsOpen && <div className="modal-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) setSettingsOpen(false); }}><section className="task-modal small-modal" role="dialog" aria-modal="true" aria-labelledby="settings-title"><header><div><p className="modal-kicker">MAKE DAYMARK YOURS</p><h2 id="settings-title">Preferences</h2></div><button className="icon-button" aria-label="Close preferences" onClick={() => setSettingsOpen(false)}>×</button></header><div className="settings-list"><label>Appearance<select value={settings.theme} onChange={event => setSettings({ ...settings, theme: event.target.value as Settings['theme'] })}><option value="light">Light · paper</option><option value="dark">Dark · evening</option></select></label><label>Task list density<select value={settings.density} onChange={event => setSettings({ ...settings, density: event.target.value as Settings['density'] })}><option value="comfortable">Comfortable</option><option value="compact">Compact</option></select></label><label>Starting view<select value={settings.startView} onChange={event => { const startView = event.target.value as Settings['startView']; setSettings({ ...settings, startView }); setActiveView(startView); setActiveProject(null); }}>{viewItems.filter(item => item.id !== 'completed').map(item => <option value={item.id} key={item.id}>{item.label}</option>)}</select></label><label>Date style<select value={settings.dateFormat} onChange={event => setSettings({ ...settings, dateFormat: event.target.value as Settings['dateFormat'] })}><option value="friendly">Feb 14</option><option value="numeric">02/14/2026</option></select></label></div><form className="reminder-settings" onSubmit={saveReminders}><h3>Email reminders</h3><label className="reminder-toggle"><span>Daily urgent &amp; due-soon summary</span><input type="checkbox" checked={reminders.enabled} onChange={event => setReminders({ ...reminders, enabled: event.target.checked })} /></label><label className="reminder-time">Send after<input type="time" value={reminders.time} onChange={event => setReminders({ ...reminders, time: event.target.value })} /></label><p>We’ll email overdue, due-today, due-soon (next 2 days), and high/urgent priority tasks using your local time ({reminders.timezone}).</p>{!reminders.email_configured && <p className="inline-error">Email delivery needs to be connected by the Daymark owner.</p>}<div className="reminder-actions"><button className="primary-button" disabled={reminderBusy}>{reminderBusy ? 'Saving…' : 'Save reminders'}</button>{reminders.email_configured && <button type="button" className="quiet-button" disabled={reminderBusy} onClick={() => void sendReminderNow()}>Send now</button>}</div></form><div className="account-settings"><h3>Account &amp; Profile</h3><div className="profile-row"><span>{account.email}</span><span className={account.email_verified ? 'verified-badge' : 'unverified-badge'}>{account.email_verified ? 'Verified' : 'Unverified'}</span>{!account.email_verified && reminders.email_configured && <button type="button" className="quiet-button" disabled={profileBusy} onClick={() => void resendVerification()}>Verify email</button>}</div><form onSubmit={saveProfile}><label className="field-label">Display name<input value={profileName} onChange={event => setProfileName(event.target.value)} required maxLength={80} /></label><label className="field-label">Time zone<input value={profileTimezone} onChange={event => setProfileTimezone(event.target.value)} required maxLength={80} placeholder="e.g. Asia/Kolkata" /></label><button className="primary-button" disabled={profileBusy}>{profileBusy ? 'Saving…' : 'Save profile'}</button></form><form className="password-form" onSubmit={changePassword}><label className="field-label">Current password<input type="password" name="current_password" required autoComplete="current-password" /></label><label className="field-label">New password<input type="password" name="new_password" required minLength={8} maxLength={128} autoComplete="new-password" placeholder="At least 8 characters" /></label><button className="quiet-button" disabled={profileBusy}>Update password</button></form></div></section></div>}
    </div>
  );
}

export default function App() {
  if (window.location.pathname === '/app' || window.location.pathname === '/app/') return <Daymark />;
  return <main className="launch-page"><div className="launch-card"><a className="wordmark" href="/app"><span className="brand-mark">d</span> daymark</a><p className="eyebrow">YOUR PERSONAL TASK SPACE</p><h1>Make room for<br /><em>what matters.</em></h1><p>Gather the small things, make a plan that feels right, and do the next one.</p><a className="primary-button" href="/app">Open Daymark <span>↗</span></a><div className="launch-foot">LOCAL WORKSPACE · YOUR TASKS · YOUR PACE</div></div><div className="launch-art"><span className="launch-orbit orbit-1" /><span className="launch-orbit orbit-2" /><span className="launch-orbit orbit-3" /><div className="launch-sticky"><span>today's note</span><strong>start somewhere<br />small.</strong><i>one thing at a time</i></div></div></main>;
}
