import calendar
import os
import secrets
import hashlib
import hmac
import html
import json
import re
import urllib.request
import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from base64 import urlsafe_b64encode, urlsafe_b64decode
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Table, Column, Text, and_, create_engine, inspect, or_, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

WEB_URL = os.getenv('WEB_URL', 'http://localhost:5174').rstrip('/')
DATABASE_URL = os.getenv('DAYMARK_DATABASE_URL', os.getenv('DATABASE_URL', 'sqlite:///./daymark.db'))
COOKIE_SECURE = os.getenv('COOKIE_SECURE', 'false').lower() == 'true'
SESSION_SECRET = os.getenv('DAYMARK_SESSION_SECRET', 'local-daymark-session-secret-change-this')

engine_options = {'pool_pre_ping': True}
if DATABASE_URL.startswith('sqlite'):
    engine_options['connect_args'] = {'check_same_thread': False}
engine = create_engine(DATABASE_URL, **engine_options)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = 'daymark_users'
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(256))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_time: Mapped[str] = mapped_column(String(5), default='08:00')
    timezone: Mapped[str] = mapped_column(String(80), default='UTC')
    last_reminded_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


task_tags = Table(
    'daymark_task_tags', Base.metadata,
    Column('task_id', ForeignKey('daymark_tasks.id', ondelete='CASCADE'), primary_key=True),
    Column('tag_id', ForeignKey('daymark_tags.id', ondelete='CASCADE'), primary_key=True),
)


class Project(Base):
    __tablename__ = 'daymark_projects'
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_sub: Mapped[str] = mapped_column(String(120), index=True)
    name: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(20), default='sage')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class Tag(Base):
    __tablename__ = 'daymark_tags'
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_sub: Mapped[str] = mapped_column(String(120), index=True)
    name: Mapped[str] = mapped_column(String(40))


class Subtask(Base):
    __tablename__ = 'daymark_subtasks'
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey('daymark_tasks.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(200))
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Task(Base):
    __tablename__ = 'daymark_tasks'
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_sub: Mapped[str] = mapped_column(String(120), index=True)
    title: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str] = mapped_column(Text, default='')
    priority: Mapped[int] = mapped_column(Integer, default=0)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    recurrence: Mapped[str] = mapped_column(String(20), default='none')
    project_id: Mapped[int | None] = mapped_column(ForeignKey('daymark_projects.id', ondelete='SET NULL'), nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    project: Mapped[Project | None] = relationship()
    tags: Mapped[list[Tag]] = relationship(secondary=task_tags, lazy='selectin')
    subtasks: Mapped[list[Subtask]] = relationship(cascade='all, delete-orphan', order_by='Subtask.position, Subtask.id', lazy='selectin')


class SubtaskInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    completed: bool = False


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    notes: str = Field(default='', max_length=5000)
    priority: int = Field(default=0, ge=0, le=4)
    start_date: date | None = None
    due_date: date | None = None
    recurrence: str = Field(default='none', pattern='^(none|daily|weekly|monthly)$')
    project_id: int | None = None
    tags: list[str] = Field(default_factory=list, max_length=12)
    subtasks: list[SubtaskInput] = Field(default_factory=list, max_length=30)


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)
    priority: int | None = Field(default=None, ge=0, le=4)
    start_date: date | None = None
    due_date: date | None = None
    recurrence: str | None = Field(default=None, pattern='^(none|daily|weekly|monthly)$')
    project_id: int | None = None
    completed: bool | None = None
    tags: list[str] | None = Field(default=None, max_length=12)
    subtasks: list[SubtaskInput] | None = Field(default=None, max_length=30)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default='sage', pattern='^(sage|blue|amber|rose|slate)$')


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str | None = Field(default=None, min_length=1, max_length=80)
    color: str | None = Field(default=None, pattern='^(sage|blue|amber|rose|slate)$')


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class Registration(Credentials):
    name: str = Field(min_length=1, max_length=80)
    timezone: str = Field(default='UTC', max_length=80)


class ReminderSettings(BaseModel):
    enabled: bool
    time: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    timezone: str = Field(min_length=1, max_length=80)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=512)
    password: str = Field(min_length=8, max_length=128)


class VerifyEmailConfirm(BaseModel):
    token: str = Field(min_length=10, max_length=512)


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str | None = Field(default=None, min_length=1, max_length=80)
    timezone: str | None = Field(default=None, min_length=1, max_length=80)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


def clean_email(email: str):
    value = email.strip().casefold()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        raise HTTPException(status_code=422, detail='Enter a valid email address.')
    return value


def hash_password(password: str):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000)
    return f"pbkdf2_sha256$600000${urlsafe_b64encode(salt).decode()}${urlsafe_b64encode(digest).decode()}"


def verify_password(password: str, stored: str):
    try:
        algorithm, rounds, salt_text, digest_text = stored.split('$')
        if algorithm != 'pbkdf2_sha256':
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), urlsafe_b64decode(salt_text), int(rounds))
        return hmac.compare_digest(urlsafe_b64encode(digest).decode(), digest_text)
    except (ValueError, TypeError):
        return False


def ensure_schema():
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    task_cols = {col['name'] for col in inspector.get_columns('daymark_tasks')}
    if 'recurrence' not in task_cols:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE daymark_tasks ADD COLUMN recurrence VARCHAR(20) NOT NULL DEFAULT 'none'"))
    user_cols = {col['name'] for col in inspector.get_columns('daymark_users')}
    if 'email_verified' not in user_cols:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE daymark_users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT 0"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_schema()
    reminder_task = asyncio.create_task(reminder_loop())
    yield
    reminder_task.cancel()
    try:
        await reminder_task
    except asyncio.CancelledError:
        pass


app = FastAPI(title='Daymark Task Manager', lifespan=lifespan)
if COOKIE_SECURE and (len(SESSION_SECRET) < 32 or SESSION_SECRET == 'local-daymark-session-secret-change-this'):
    raise RuntimeError('Set a long, random DAYMARK_SESSION_SECRET before running Daymark with secure cookies.')
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie='daymark_session', same_site='none' if COOKIE_SECURE else 'lax',
    https_only=COOKIE_SECURE,
)
app.add_middleware(
    CORSMiddleware, allow_origins=[WEB_URL], allow_credentials=True,
    allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
    allow_headers=['Content-Type', 'X-CSRF-Token'],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def current_user(request: Request, db: Session = Depends(get_db)):
    user_id = request.session.get('user_id')
    user = db.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(status_code=401, detail='Please sign in to continue.')
    return {'sub': str(user.id), 'name': user.name, 'email': user.email}


def user_response(user: User):
    return {
        'id': user.id,
        'name': user.name,
        'email': user.email,
        'email_verified': bool(user.email_verified),
        'timezone': user.timezone,
    }


def token_serializer():
    return URLSafeTimedSerializer(SESSION_SECRET)


def make_token(payload: dict, salt: str) -> str:
    return token_serializer().dumps(payload, salt=salt)


def read_token(token: str, salt: str, max_age: int) -> dict | None:
    try:
        return token_serializer().loads(token, salt=salt, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None


def new_csrf(request: Request):
    request.session.clear()
    request.session['csrf_token'] = secrets.token_urlsafe(32)


DUE_SOON_DAYS = 2
PRIORITY_LABELS = {1: 'Low', 2: 'Medium', 3: 'High', 4: 'Urgent'}


def email_configured():
    has_from = bool(os.getenv('DAYMARK_SMTP_FROM'))
    has_brevo_api = bool(os.getenv('DAYMARK_BREVO_API_KEY') or os.getenv('BREVO_API_KEY'))
    has_smtp = bool(os.getenv('DAYMARK_SMTP_HOST'))
    return has_from and (has_brevo_api or has_smtp)


def attention_tasks(db: Session, owner_sub: str, local_today: date) -> list[Task]:
    soon_cutoff = local_today + timedelta(days=DUE_SOON_DAYS)
    return db.scalars(select(Task).where(
        Task.owner_sub == owner_sub,
        Task.completed.is_(False),
        or_(
            Task.due_date <= soon_cutoff,
            Task.priority >= 3,
            and_(Task.due_date.is_(None), Task.start_date <= local_today),
        ),
    ).order_by(
        Task.priority.desc(),
        Task.due_date.is_(None),
        Task.due_date,
        Task.position,
        Task.created_at,
    )).all()


def format_reminder_line(task: Task, local_today: date) -> str:
    tags = []
    if task.priority in PRIORITY_LABELS:
        tags.append(PRIORITY_LABELS[task.priority])
    if task.due_date:
        delta = (task.due_date - local_today).days
        if delta < 0:
            days = abs(delta)
            tags.append(f"overdue by {days} day{'s' if days != 1 else ''}")
        elif delta == 0:
            tags.append('due today')
        elif delta == 1:
            tags.append('1 day left')
        elif delta <= DUE_SOON_DAYS:
            tags.append(f'{delta} days left')
        else:
            tags.append(f'due {task.due_date.isoformat()}')
    suffix = f" ({', '.join(tags)})" if tags else ''
    return f"• {task.title}{suffix}"


def send_email_message(email: str, subject: str, text_body: str, html_body: str | None = None):
    sender = os.getenv('DAYMARK_SMTP_FROM')
    brevo_key = os.getenv('DAYMARK_BREVO_API_KEY') or os.getenv('BREVO_API_KEY')
    if brevo_key:
        payload = {
            'sender': {'email': sender, 'name': 'Daymark'},
            'to': [{'email': email}],
            'subject': subject,
            'textContent': text_body,
        }
        if html_body:
            payload['htmlContent'] = html_body
        req = urllib.request.Request(
            'https://api.brevo.com/v3/smtp/email',
            data=json.dumps(payload).encode('utf-8'),
            headers={'api-key': brevo_key, 'Content-Type': 'application/json', 'Accept': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status >= 400:
                raise RuntimeError(f'Brevo API returned {resp.status}')
        return

    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = sender
    message['To'] = email
    message.set_content(text_body)
    if html_body:
        message.add_alternative(html_body, subtype='html')
    host = os.getenv('DAYMARK_SMTP_HOST')
    port = int(os.getenv('DAYMARK_SMTP_PORT', '587'))
    with smtplib.SMTP(host, port, timeout=20) as server:
        server.starttls(context=ssl.create_default_context())
        username = os.getenv('DAYMARK_SMTP_USER')
        password = os.getenv('DAYMARK_SMTP_PASSWORD')
        if username:
            server.login(username, password or '')
        server.send_message(message)


def render_email_html(title: str, intro: str, body_html: str, cta_label: str = 'Open Daymark', cta_url: str | None = None) -> str:
    url = html.escape(cta_url or f'{WEB_URL}/app')
    return (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f6f5f0;color:#30332d;'
        'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;">'
        '<div style="max-width:560px;margin:0 auto;background:#fbfaf6;border:1px solid #e7e5dc;'
        'border-radius:10px;padding:24px;">'
        '<div style="font-size:16px;font-weight:700;margin-bottom:16px;color:#30332d;">'
        '<span style="display:inline-block;width:24px;height:24px;line-height:24px;text-align:center;'
        'border-radius:6px;background:#68785b;color:#fff;font-family:Georgia,serif;font-style:italic;'
        'margin-right:8px;">d</span>daymark</div>'
        f'<h2 style="margin:0 0 10px;font-family:Georgia,serif;font-weight:500;font-size:22px;">{html.escape(title)}</h2>'
        f'<p style="margin:0 0 18px;color:#62645b;font-size:14px;line-height:1.6;">{html.escape(intro)}</p>'
        f'{body_html}'
        f'<div style="margin-top:22px;"><a href="{url}" style="display:inline-block;padding:11px 18px;'
        'border-radius:7px;background:#68785b;color:#fff;text-decoration:none;font-size:13px;font-weight:600;">'
        f'{html.escape(cta_label)}</a></div>'
        '</div></body></html>'
    )


def format_task_html_item(task: Task, today: date) -> str:
    badges = []
    if task.priority in PRIORITY_LABELS:
        color = '#a24f43' if task.priority >= 3 else '#68785b'
        badges.append(
            f'<span style="display:inline-block;padding:2px 6px;border-radius:4px;background:#f0efe8;'
            f'color:{color};font-size:11px;font-weight:600;margin-left:6px;">{PRIORITY_LABELS[task.priority]}</span>'
        )
    if task.due_date:
        delta = (task.due_date - today).days
        if delta < 0:
            due_text = f"Overdue by {abs(delta)}d"
            due_color = '#a24f43'
        elif delta == 0:
            due_text = 'Due today'
            due_color = '#a24f43'
        elif delta == 1:
            due_text = '1 day left'
            due_color = '#b08a55'
        elif delta <= DUE_SOON_DAYS:
            due_text = f'{delta} days left'
            due_color = '#b08a55'
        else:
            due_text = f'Due {task.due_date.isoformat()}'
            due_color = '#888a80'
        badges.append(
            f'<span style="display:inline-block;margin-left:8px;font-size:12px;color:{due_color};">{html.escape(due_text)}</span>'
        )
    return (
        '<li style="padding:8px 0;border-bottom:1px solid #e7e5dc;font-size:14px;line-height:1.4;">'
        f'<strong>{html.escape(task.title)}</strong>{"".join(badges)}</li>'
    )


def send_reminder_email(email: str, name: str, tasks: list[Task], local_today: date | None = None):
    today = local_today or date.today()
    soon_cutoff = today + timedelta(days=DUE_SOON_DAYS)
    first_group = [t for t in tasks if (t.due_date and t.due_date < today) or t.priority == 4]
    first_ids = {t.id for t in first_group}
    soon_group = [t for t in tasks if t.id not in first_ids and t.due_date and t.due_date <= soon_cutoff]
    soon_ids = {t.id for t in soon_group}
    other_group = [t for t in tasks if t.id not in first_ids and t.id not in soon_ids]

    subject = f"Daymark: {len(tasks)} task{'s' if len(tasks) != 1 else ''} need your attention"
    lines = [f"Hi {name},", '', 'Here are your tasks that need attention first or have less time left:', '']
    html_sections = []
    groups = [
        ('Needs to be completed first (Overdue / Urgent)', first_group),
        (f'Less time left (Due today or within {DUE_SOON_DAYS} days)', soon_group),
        ('High priority & active tasks', other_group),
    ]
    for heading, group in groups:
        if not group:
            continue
        lines.append(f'{heading}:')
        lines.extend(format_reminder_line(task, today) for task in group)
        lines.append('')
        items_html = ''.join(format_task_html_item(task, today) for task in group)
        html_sections.append(
            f'<h3 style="margin:16px 0 6px;font-size:12px;text-transform:uppercase;letter-spacing:0.06em;color:#888a80;">'
            f'{html.escape(heading)}</h3><ul style="list-style:none;padding:0;margin:0;">{items_html}</ul>'
        )
    lines.append('Open Daymark to update your list.')
    html_body = render_email_html(
        f"Hi {name}, here is your task summary",
        'These tasks need attention first or have less time left to complete.',
        ''.join(html_sections),
    )
    send_email_message(email, subject, '\n'.join(lines), html_body)


def send_verification_email(user: User):
    token = make_token({'uid': user.id, 'email': user.email}, salt='daymark-verify')
    verify_url = f'{WEB_URL}/app?verify_token={token}'
    text_body = f"Hi {user.name},\n\nVerify your Daymark email address by opening:\n{verify_url}\n\nThis link expires in 24 hours."
    html_body = render_email_html(
        'Verify your email address',
        f'Hi {user.name}, confirm your email address for your Daymark account. This link expires in 24 hours.',
        '',
        cta_label='Verify email address',
        cta_url=verify_url,
    )
    send_email_message(user.email, 'Daymark: Verify your email address', text_body, html_body)


def send_password_reset_email(user: User):
    token = make_token({'uid': user.id, 'email': user.email}, salt='daymark-reset')
    reset_url = f'{WEB_URL}/app?reset_token={token}'
    text_body = f"Hi {user.name},\n\nReset your Daymark password by opening:\n{reset_url}\n\nThis link expires in 1 hour."
    html_body = render_email_html(
        'Reset your password',
        f'Hi {user.name}, we received a request to reset your Daymark password. This link expires in 1 hour.',
        '',
        cta_label='Reset password',
        cta_url=reset_url,
    )
    send_email_message(user.email, 'Daymark: Reset your password', text_body, html_body)


def send_login_alert_email(user: User, client_ip: str | None = None, user_agent: str | None = None):
    now_utc = datetime.now(timezone.utc)
    try:
        local_time = now_utc.astimezone(ZoneInfo(user.timezone))
        when = local_time.strftime('%Y-%m-%d %H:%M %Z')
    except ZoneInfoNotFoundError:
        when = now_utc.strftime('%Y-%m-%d %H:%M UTC')
    details = [f'Time: {when}']
    if client_ip:
        details.append(f'IP address: {client_ip}')
    if user_agent:
        details.append(f'Device: {user_agent[:160]}')
    text_body = (
        f"Hi {user.name},\n\n"
        "A new sign-in to your Daymark account just occurred.\n\n"
        + '\n'.join(details)
        + "\n\nIf this wasn't you, reset your password immediately in Daymark."
    )
    detail_items = ''.join(
        f'<li style="padding:6px 0;border-bottom:1px solid #e7e5dc;font-size:13px;color:#30332d;">{html.escape(item)}</li>'
        for item in details
    )
    html_body = render_email_html(
        'New sign-in to your Daymark account',
        f'Hi {user.name}, we noticed a new sign-in to your account. If this was you, no action is needed.',
        f'<ul style="list-style:none;padding:0;margin:0 0 12px;">{detail_items}</ul>'
        '<p style="margin:8px 0 0;color:#888a80;font-size:12px;">If you did not sign in, please reset your password right away.</p>',
        cta_label='Open Daymark',
    )
    try:
        send_email_message(user.email, 'Daymark: New sign-in to your account', text_body, html_body)
    except Exception as exc:
        print(f'[daymark-email] login alert failed for {user.email}: {exc!r}', flush=True)


async def reminder_loop():
    while True:
        try:
            await deliver_due_reminders()
        except Exception:
            # A transient mail/DB error should not stop future reminder runs.
            pass
        await asyncio.sleep(60)


async def deliver_due_reminders():
    if not email_configured():
        return
    with SessionLocal() as db:
        users = db.scalars(select(User).where(User.reminder_enabled.is_(True))).all()
        now_utc = datetime.now(timezone.utc)
        for user in users:
            try:
                local_now = now_utc.astimezone(ZoneInfo(user.timezone))
            except ZoneInfoNotFoundError:
                continue
            if local_now.strftime('%H:%M') < user.reminder_time or user.last_reminded_on == local_now.date():
                continue
            tasks = attention_tasks(db, str(user.id), local_now.date())
            if not tasks:
                user.last_reminded_on = local_now.date()
                db.commit()
                continue
            try:
                await asyncio.to_thread(send_reminder_email, user.email, user.name, tasks, local_now.date())
            except Exception:
                continue
            user.last_reminded_on = local_now.date()
            db.commit()


def check_csrf(request: Request):
    expected = request.session.get('csrf_token')
    supplied = request.headers.get('x-csrf-token')
    if not expected or not supplied or not secrets.compare_digest(expected, supplied):
        raise HTTPException(status_code=403, detail='Your session token is missing or expired. Refresh and try again.')


def user_project(db: Session, project_id: int | None, owner_sub: str):
    if project_id is None:
        return None
    project = db.scalar(select(Project).where(Project.id == project_id, Project.owner_sub == owner_sub))
    if not project:
        raise HTTPException(status_code=404, detail='Project not found.')
    return project


def get_tags(db: Session, names: list[str], owner_sub: str):
    clean = list(dict.fromkeys(name.strip().lstrip('#')[:40] for name in names if name.strip().lstrip('#')))
    if len(clean) > 12:
        raise HTTPException(status_code=422, detail='A task can have up to 12 tags.')
    tags = []
    for name in clean:
        tag = db.scalar(select(Tag).where(Tag.owner_sub == owner_sub, Tag.name == name))
        if tag is None:
            tag = Tag(owner_sub=owner_sub, name=name)
            db.add(tag)
            db.flush()
        tags.append(tag)
    return tags


def build_subtasks(items: list[SubtaskInput]) -> list[Subtask]:
    subtasks = []
    for index, item in enumerate(items):
        title = item.title.strip()
        if title:
            subtasks.append(Subtask(title=title[:200], completed=item.completed, position=index))
    return subtasks


def next_recurrence_date(value: date, recurrence: str) -> date:
    if recurrence == 'daily':
        return value + timedelta(days=1)
    if recurrence == 'weekly':
        return value + timedelta(weeks=1)
    if recurrence == 'monthly':
        month = value.month + 1
        year = value.year + (month - 1) // 12
        month = ((month - 1) % 12) + 1
        day = min(value.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)
    return value


def task_json(task: Task):
    return {
        'id': task.id, 'title': task.title, 'notes': task.notes,
        'priority': task.priority,
        'start_date': task.start_date.isoformat() if task.start_date else None,
        'due_date': task.due_date.isoformat() if task.due_date else None,
        'recurrence': task.recurrence or 'none',
        'project_id': task.project_id,
        'project_name': task.project.name if task.project else None,
        'completed': task.completed,
        'completed_at': task.completed_at.isoformat() if task.completed_at else None,
        'position': task.position, 'tags': [tag.name for tag in task.tags],
        'subtasks': [{'id': s.id, 'title': s.title, 'completed': s.completed} for s in task.subtasks],
        'created_at': task.created_at.isoformat(),
    }


def project_json(project: Project):
    return {'id': project.id, 'name': project.name, 'color': project.color}


@app.get('/health')
def health():
    return {'status': 'ok', 'service': 'daymark'}


@app.get('/api/me')
def me(request: Request, db: Session = Depends(get_db)):
    if not request.session.get('csrf_token'):
        request.session['csrf_token'] = secrets.token_urlsafe(32)
    user = db.get(User, request.session.get('user_id')) if request.session.get('user_id') else None
    return {'csrf_token': request.session['csrf_token'], 'user': user_response(user) if user else None}


@app.post('/api/auth/register')
def register(payload: Registration, request: Request, db: Session = Depends(get_db)):
    check_csrf(request)
    email = clean_email(payload.email)
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail='An account with that email already exists.')
    try:
        ZoneInfo(payload.timezone)
    except ZoneInfoNotFoundError:
        raise HTTPException(status_code=422, detail='Choose a valid time zone.')
    user = User(email=email, name=payload.name.strip(), password_hash=hash_password(payload.password), timezone=payload.timezone)
    if not user.name:
        raise HTTPException(status_code=422, detail='Name is required.')
    db.add(user)
    try:
        db.flush()
        # Carry the old single-workspace data into the first account so local
        # preview users do not lose tasks when they create an account.
        if db.scalar(select(User.id).where(User.id != user.id)) is None:
            for model in (Task, Project, Tag):
                db.query(model).filter(model.owner_sub == 'local-user').update({model.owner_sub: str(user.id)})
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail='Could not create the account. Check the email and try again.')
    db.refresh(user)
    new_csrf(request)
    request.session['user_id'] = user.id
    if email_configured():
        try:
            send_verification_email(user)
        except Exception:
            pass
    return {'csrf_token': request.session['csrf_token'], 'user': user_response(user)}


@app.post('/api/auth/login')
def login(payload: Credentials, request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    check_csrf(request)
    email = clean_email(payload.email)
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail='Email or password is incorrect.')
    new_csrf(request)
    request.session['user_id'] = user.id
    if email_configured():
        client_ip = (request.headers.get('x-forwarded-for') or (request.client.host if request.client else '')).split(',')[0].strip() or None
        user_agent = request.headers.get('user-agent')
        background_tasks.add_task(send_login_alert_email, user, client_ip, user_agent)
    return {'csrf_token': request.session['csrf_token'], 'user': user_response(user)}


@app.post('/api/auth/logout')
def logout(request: Request):
    check_csrf(request)
    request.session.pop('user_id', None)
    return Response(status_code=204)


@app.patch('/api/me')
def update_profile(payload: ProfileUpdate, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    account = db.get(User, int(user['sub']))
    fields = payload.model_dump(exclude_unset=True)
    if 'name' in fields:
        name = (fields['name'] or '').strip()
        if not name:
            raise HTTPException(status_code=422, detail='Name is required.')
        account.name = name
    if 'timezone' in fields:
        tz = (fields['timezone'] or '').strip()
        try:
            ZoneInfo(tz)
        except ZoneInfoNotFoundError:
            raise HTTPException(status_code=422, detail='Choose a valid time zone.')
        account.timezone = tz
    db.commit()
    db.refresh(account)
    return user_response(account)


@app.post('/api/auth/change-password', status_code=204)
def change_password(payload: PasswordChange, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    account = db.get(User, int(user['sub']))
    if not verify_password(payload.current_password, account.password_hash):
        raise HTTPException(status_code=401, detail='Current password is incorrect.')
    account.password_hash = hash_password(payload.new_password)
    db.commit()
    return Response(status_code=204)


@app.post('/api/auth/verify-email/send')
async def send_verify_email(request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    if not email_configured():
        raise HTTPException(status_code=400, detail='Email delivery is not configured on the server.')
    account = db.get(User, int(user['sub']))
    if account.email_verified:
        return {'detail': 'Your email is already verified.'}
    try:
        await asyncio.to_thread(send_verification_email, account)
    except Exception:
        raise HTTPException(status_code=502, detail='Could not send verification email.')
    return {'detail': 'Verification email sent. Check your inbox.'}


@app.post('/api/auth/verify-email/confirm')
def confirm_verify_email(payload: VerifyEmailConfirm, request: Request, db: Session = Depends(get_db)):
    check_csrf(request)
    data = read_token(payload.token, salt='daymark-verify', max_age=86400)
    if not data:
        raise HTTPException(status_code=400, detail='Verification link is invalid or has expired.')
    account = db.get(User, data.get('uid'))
    if not account or account.email != data.get('email'):
        raise HTTPException(status_code=400, detail='Verification link is invalid.')
    account.email_verified = True
    db.commit()
    return {'verified': True, 'user': user_response(account)}


@app.post('/api/auth/forgot-password')
async def forgot_password(payload: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    check_csrf(request)
    if not email_configured():
        raise HTTPException(status_code=400, detail='Password reset requires email delivery (SMTP) to be configured on the server.')
    email = clean_email(payload.email)
    account = db.scalar(select(User).where(User.email == email))
    if account:
        try:
            await asyncio.to_thread(send_password_reset_email, account)
        except Exception:
            raise HTTPException(status_code=502, detail='Could not send password reset email.')
    return {'detail': 'If an account exists for that email, a reset link has been sent.'}


@app.post('/api/auth/reset-password')
def reset_password(payload: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    check_csrf(request)
    data = read_token(payload.token, salt='daymark-reset', max_age=3600)
    if not data:
        raise HTTPException(status_code=400, detail='Reset link is invalid or has expired.')
    account = db.get(User, data.get('uid'))
    if not account or account.email != data.get('email'):
        raise HTTPException(status_code=400, detail='Reset link is invalid.')
    account.password_hash = hash_password(payload.password)
    db.commit()
    return {'detail': 'Password updated. You can now sign in.'}


@app.get('/api/reminders')
def get_reminders(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    account = db.get(User, int(user['sub']))
    return {'enabled': account.reminder_enabled, 'time': account.reminder_time,
            'timezone': account.timezone, 'email_configured': email_configured()}


@app.post('/api/reminders/send-now')
async def send_reminder_now(request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    if not email_configured():
        raise HTTPException(status_code=400, detail='Email delivery is not configured on the server.')
    account = db.get(User, int(user['sub']))
    try:
        local_today = datetime.now(timezone.utc).astimezone(ZoneInfo(account.timezone)).date()
    except ZoneInfoNotFoundError:
        local_today = date.today()
    tasks = attention_tasks(db, str(account.id), local_today)
    if not tasks:
        return {'sent': False, 'count': 0, 'detail': 'No urgent, overdue, or due-soon tasks to email right now.'}
    try:
        await asyncio.to_thread(send_reminder_email, account.email, account.name, tasks, local_today)
    except Exception:
        raise HTTPException(status_code=502, detail='Could not send email. Check SMTP settings and try again.')
    return {'sent': True, 'count': len(tasks), 'detail': f"Sent reminder email with {len(tasks)} task{'s' if len(tasks) != 1 else ''}."}


@app.put('/api/reminders')
def update_reminders(payload: ReminderSettings, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    try:
        ZoneInfo(payload.timezone)
    except ZoneInfoNotFoundError:
        raise HTTPException(status_code=422, detail='Choose a valid time zone.')
    account = db.get(User, int(user['sub']))
    account.reminder_enabled = payload.enabled
    account.reminder_time = payload.time
    account.timezone = payload.timezone
    db.commit()
    return {'enabled': account.reminder_enabled, 'time': account.reminder_time,
            'timezone': account.timezone, 'email_configured': email_configured()}


@app.post('/api/reminders/send-now')
async def send_reminder_now(request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    if not email_configured():
        raise HTTPException(status_code=400, detail='Email delivery is not configured on the server.')
    account = db.get(User, int(user['sub']))
    try:
        local_today = datetime.now(timezone.utc).astimezone(ZoneInfo(account.timezone)).date()
    except ZoneInfoNotFoundError:
        local_today = date.today()
    tasks = attention_tasks(db, str(account.id), local_today)
    if not tasks:
        return {'sent': False, 'count': 0, 'detail': 'No urgent, overdue, or due-soon tasks to email right now.'}
    try:
        await asyncio.to_thread(send_reminder_email, account.email, account.name, tasks, local_today)
    except Exception:
        raise HTTPException(status_code=502, detail='Could not send email. Check SMTP settings and try again.')
    return {'sent': True, 'count': len(tasks), 'detail': f"Sent reminder email with {len(tasks)} task{'s' if len(tasks) != 1 else ''}."}


@app.get('/api/tasks/counts')
def task_counts(today: date | None = None, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    today = today or date.today()
    base = select(Task.id).where(Task.owner_sub == user['sub'])
    open_base = base.where(Task.completed.is_(False))
    return {
        'today': len(db.scalars(open_base.where(or_(Task.start_date <= today, Task.due_date <= today))).all()),
        'inbox': len(db.scalars(open_base.where(Task.project_id.is_(None), Task.start_date.is_(None), Task.due_date.is_(None))).all()),
        'upcoming': len(db.scalars(open_base.where(or_(Task.start_date > today, and_(Task.start_date.is_(None), Task.due_date > today)))).all()),
        'all': len(db.scalars(open_base).all()),
        'completed': len(db.scalars(base.where(Task.completed.is_(True))).all()),
    }


@app.get('/api/tasks')
def list_tasks(
    request: Request,
    view: str = Query(default='all', pattern='^(all|inbox|today|upcoming|completed)$'),
    q: str = Query(default='', max_length=200),
    priority: int | None = Query(default=None, ge=0, le=4),
    project_id: int | None = None,
    tag: str | None = Query(default=None, max_length=40),
    today: date | None = None,
    db: Session = Depends(get_db), user: dict = Depends(current_user),
):
    today = today or date.today()
    statement = select(Task).where(Task.owner_sub == user['sub'])
    if view == 'completed':
        statement = statement.where(Task.completed.is_(True))
    else:
        statement = statement.where(Task.completed.is_(False))
        if view == 'inbox':
            statement = statement.where(Task.project_id.is_(None), Task.start_date.is_(None), Task.due_date.is_(None))
        elif view == 'today':
            statement = statement.where(or_(Task.start_date <= today, Task.due_date <= today))
        elif view == 'upcoming':
            statement = statement.where(or_(Task.start_date > today, and_(Task.start_date.is_(None), Task.due_date > today)))
    if q.strip():
        needle = f'%{q.strip()}%'
        statement = statement.where(or_(Task.title.ilike(needle), Task.notes.ilike(needle)))
    if priority is not None:
        statement = statement.where(Task.priority == priority)
    if project_id is not None:
        statement = statement.where(Task.project_id == project_id)
    if tag and tag.strip():
        clean_tag = tag.strip().lstrip('#')[:40]
        statement = statement.where(Task.tags.any(and_(Tag.owner_sub == user['sub'], Tag.name == clean_tag)))
    tasks = db.scalars(statement.order_by(Task.completed, Task.due_date.is_(None), Task.due_date, Task.position, Task.created_at.desc())).all()
    return [task_json(task) for task in tasks]


@app.post('/api/tasks')
def create_task(payload: TaskCreate, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    if payload.due_date and payload.start_date and payload.due_date < payload.start_date:
        raise HTTPException(status_code=422, detail='The due date cannot be before the start date.')
    project = user_project(db, payload.project_id, user['sub'])
    task = Task(
        owner_sub=user['sub'], title=payload.title.strip(), notes=payload.notes.strip(),
        priority=payload.priority, start_date=payload.start_date, due_date=payload.due_date,
        recurrence=payload.recurrence, project=project, position=0,
        tags=get_tags(db, payload.tags, user['sub']),
        subtasks=build_subtasks(payload.subtasks),
    )
    if not task.title:
        raise HTTPException(status_code=422, detail='Task title is required.')
    db.add(task)
    db.commit()
    db.refresh(task)
    return task_json(task)


@app.patch('/api/tasks/{task_id}')
def update_task(task_id: int, payload: TaskUpdate, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    task = db.scalar(select(Task).where(Task.id == task_id, Task.owner_sub == user['sub']))
    if not task:
        raise HTTPException(status_code=404, detail='Task not found.')
    fields = payload.model_dump(exclude_unset=True)
    was_completed = task.completed
    for key in ('title', 'notes', 'priority', 'completed', 'recurrence'):
        if key in fields and fields[key] is None:
            raise HTTPException(status_code=422, detail=f'{key.replace("_", " ").capitalize()} cannot be empty.')
    if 'title' in fields:
        fields['title'] = fields['title'].strip()
        if not fields['title']:
            raise HTTPException(status_code=422, detail='Task title is required.')
    start_date = fields.get('start_date', task.start_date)
    due_date = fields.get('due_date', task.due_date)
    if due_date and start_date and due_date < start_date:
        raise HTTPException(status_code=422, detail='The due date cannot be before the start date.')
    if 'project_id' in fields:
        task.project = user_project(db, fields.pop('project_id'), user['sub'])
    if 'tags' in fields:
        task.tags = get_tags(db, fields.pop('tags') or [], user['sub'])
    if 'subtasks' in fields:
        task.subtasks = build_subtasks(payload.subtasks or [])
        fields.pop('subtasks')
    for key, value in fields.items():
        if key == 'completed':
            task.completed_at = datetime.now(timezone.utc) if value else None
        setattr(task, key, value)
    if not was_completed and task.completed and task.recurrence in ('daily', 'weekly', 'monthly'):
        next_due = next_recurrence_date(task.due_date or date.today(), task.recurrence)
        next_start = next_recurrence_date(task.start_date, task.recurrence) if task.start_date else None
        db.add(Task(
            owner_sub=task.owner_sub, title=task.title, notes=task.notes,
            priority=task.priority, start_date=next_start, due_date=next_due,
            recurrence=task.recurrence, project_id=task.project_id, position=task.position,
            tags=list(task.tags),
            subtasks=[Subtask(title=s.title, completed=False, position=s.position) for s in task.subtasks],
        ))
    db.commit()
    db.refresh(task)
    return task_json(task)


@app.delete('/api/tasks/{task_id}', status_code=204)
def delete_task(task_id: int, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    task = db.scalar(select(Task).where(Task.id == task_id, Task.owner_sub == user['sub']))
    if not task:
        raise HTTPException(status_code=404, detail='Task not found.')
    db.delete(task)
    db.commit()
    return Response(status_code=204)


@app.get('/api/projects')
def list_projects(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    projects = db.scalars(select(Project).where(Project.owner_sub == user['sub']).order_by(Project.name)).all()
    return [project_json(project) for project in projects]


@app.post('/api/projects')
def create_project(payload: ProjectCreate, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail='Project name is required.')
    existing = db.scalar(select(Project).where(Project.owner_sub == user['sub'], Project.name == name))
    if existing:
        raise HTTPException(status_code=409, detail='A project with that name already exists.')
    project = Project(owner_sub=user['sub'], name=name, color=payload.color)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project_json(project)


@app.patch('/api/projects/{project_id}')
def update_project(project_id: int, payload: ProjectUpdate, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    project = db.scalar(select(Project).where(Project.id == project_id, Project.owner_sub == user['sub']))
    if not project:
        raise HTTPException(status_code=404, detail='Project not found.')
    fields = payload.model_dump(exclude_unset=True)
    if 'name' in fields:
        if fields['name'] is None or not fields['name'].strip():
            raise HTTPException(status_code=422, detail='Project name is required.')
        name = fields['name'].strip()
        existing = db.scalar(select(Project).where(Project.owner_sub == user['sub'], Project.name == name, Project.id != project_id))
        if existing:
            raise HTTPException(status_code=409, detail='A project with that name already exists.')
        project.name = name
    if 'color' in fields:
        if fields['color'] is None:
            raise HTTPException(status_code=422, detail='Project color is required.')
        project.color = fields['color']
    db.commit()
    db.refresh(project)
    return project_json(project)


@app.delete('/api/projects/{project_id}', status_code=204)
def delete_project(project_id: int, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    project = db.scalar(select(Project).where(Project.id == project_id, Project.owner_sub == user['sub']))
    if not project:
        raise HTTPException(status_code=404, detail='Project not found.')
    db.delete(project)
    db.commit()
    return Response(status_code=204)


@app.get('/api/tags')
def list_tags(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    tags = db.scalars(select(Tag).where(Tag.owner_sub == user['sub']).order_by(Tag.name)).all()
    return [{'id': tag.id, 'name': tag.name} for tag in tags]


@app.post('/api/tags')
def create_tag(payload: TagCreate, request: Request, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    check_csrf(request)
    name = payload.name.strip().lstrip('#')[:40]
    if not name:
        raise HTTPException(status_code=422, detail='Tag name is required.')
    tag = db.scalar(select(Tag).where(Tag.owner_sub == user['sub'], Tag.name == name))
    if tag is None:
        tag = Tag(owner_sub=user['sub'], name=name)
        db.add(tag)
        db.commit()
        db.refresh(tag)
    return {'id': tag.id, 'name': tag.name}
