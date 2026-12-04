"""Telegram inline control panel. All writes require a private admin chat."""
import asyncio
import os
import signal
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
import core

router=Router(name='media-ui')
ADMINS={int(x.strip()) for x in os.environ['ADMIN_IDS'].split(',') if x.strip()}
ENABLED=os.getenv('PUBLISH_ENABLED','0')=='1'
sessions={}
lock=asyncio.Lock()
login=None
STATUS={'queued':'В очереди','running':'Обработка','prepared':'Подготовлен','review':'Проверить','confirmed':'Подтверждён','cancelled':'Отменён'}

def allowed(user,chat):
    return user is not None and user.id in ADMINS and chat is not None and chat.type=='private'

def state(uid):
    return sessions.setdefault(uid,{'token':'','step':'','draft':{},'options':{}})

def keyboard(uid,rows,step='',options=None):
    s=state(uid); s['token']=uuid.uuid4().hex[:10]; s['step']=step; s['options']=options or {}
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label,callback_data=f"tm:{s['token']}:{action}") for label,action in row]
        for row in rows
    ])

HOME=[('🏠 Главное меню','home')]
async def screen(m,uid,text,rows,step='',options=None):
    await m.answer(text,reply_markup=keyboard(uid,rows,step,options))

async def home(m,uid):
    state(uid)['draft']={}
    with core.db() as c:
        a=c.execute('SELECT count(*) FROM accounts').fetchone()[0]
        v=c.execute('SELECT count(*) FROM videos').fetchone()[0]
        q=c.execute("SELECT count(*) FROM jobs WHERE status='queued'").fetchone()[0]
        paused=c.execute("SELECT 1 FROM settings WHERE key='paused' AND value='1'").fetchone()
    await screen(m,uid,f'TITAN MEDIA BOT\nАккаунты: {a} | Видео: {v} | В очереди: {q}\nОчередь: {"пауза" if paused else "активна"}\nРежим: {"публикация" if ENABLED else "подготовка"}',[
        [('👥 Аккаунты','accounts'),('🎬 Видео','videos')],
        [('📤 Загрузить','upload'),('🎵 Звуки','sounds')],
        [('📅 Новая публикация','new'),('📋 Очередь','queue')],
        [('⏸ Пауза','pause'),('▶️ Продолжить','resume')],
        [('⚙️ Настройки','settings')]])

async def accounts(m,uid):
    with core.db() as c: names=[r[0] for r in c.execute('SELECT name FROM accounts ORDER BY name LIMIT 40')]
    rows=[[(f'{"🟢" if core.cookie_path(n).exists() else "⚪"} @{n}',f'a{i}')] for i,n in enumerate(names)]
    rows += [[('➕ Добавить аккаунт','add_account')],HOME]
    await screen(m,uid,'Аккаунты (до 40 в списке). Зелёный: файл сессии сохранён, но срок действия не проверен.',rows,options={f'a{i}':n for i,n in enumerate(names)})

async def account(m,uid,name):
    state(uid)['draft']={'account':name}
    rows=[[('🔑 Открыть вход в TikTok','login_start')]]
    if login and login['uid']==uid and login['account']==name:
        rows += [[('💾 Сохранить вход','login_save'),('✖️ Закрыть вход','login_cancel')]]
    rows += [[('⬅️ Аккаунты','accounts')],HOME]
    await screen(m,uid,f'@{name}\nСессия: {"сохранена" if core.cookie_path(name).exists() else "не добавлена"}\nВход выполняется вручную через VNC; пароль и код не отправляй боту.',rows)

async def videos(m,uid,choose=False):
    with core.db() as c:
        query='SELECT id FROM videos'
        if choose: query+=" WHERE id NOT IN (SELECT video FROM jobs)"
        ids=[r[0] for r in c.execute(query+' ORDER BY rowid DESC LIMIT 30')]
    rows=[[(f'🎞 {v}',f'v{i}')] for i,v in enumerate(ids)]
    rows += [[('📤 Загрузить видео','upload')],HOME]
    await screen(m,uid,'Выбери исходник для публикации:' if choose else 'Последние 30 исходников:',rows,step='pick_video' if choose else 'browse_video',options={f'v{i}':v for i,v in enumerate(ids)})

async def video(m,uid,vid):
    state(uid)['draft']={'video':vid}
    await screen(m,uid,f'Видео {vid}',[[('👁 Предпросмотр','preview'),('📅 Запланировать','video_post')],[('⬅️ Видео','videos')],HOME])

async def choose_account(m,uid):
    with core.db() as c: names=[r[0] for r in c.execute('SELECT name FROM accounts ORDER BY name LIMIT 40') if core.cookie_path(r[0]).exists()]
    rows=[[(f'@{n}',f'a{i}')] for i,n in enumerate(names)]
    rows += [[('👥 Аккаунты','accounts')],HOME]
    await screen(m,uid,'Выбери авторизованный аккаунт:' if names else 'Нет аккаунтов с сохранённой сессией.',rows,step='pick_account',options={f'a{i}':n for i,n in enumerate(names)})

async def sounds(m,uid,choose=False):
    with core.db() as c: names=[r[0] for r in c.execute('SELECT name FROM sounds ORDER BY rank,name LIMIT 50')]
    if choose:
        rows=[[(n[:60],f's{i}')] for i,n in enumerate(names)]
        rows += [[('Без звука','silent')],HOME]
        await screen(m,uid,'Выбери разрешённый трек для этого ролика:',rows,step='pick_sound',options={f's{i}':n for i,n in enumerate(names)})
    else:
        text='Список звуков:\n'+('\n'.join(f'{i}. {n}' for i,n in enumerate(names,1))[:3400] or 'Пока пуст.')
        await screen(m,uid,text+'\nТренды: https://ads.tiktok.com/business/creativecenter/',[[('✏️ Изменить список','edit_sounds')],HOME])

async def timing(m,uid):
    await screen(m,uid,f'Когда опубликовать? Часовой пояс: {core.TZ.key}',[
        [('Сейчас','now'),('Через 1 час','hour')],
        [('Через 24 часа','day'),('📅 Дата и время','custom_time')],HOME],step='pick_time')

async def review(m,uid):
    d=state(uid)['draft']
    due=datetime.fromtimestamp(d['due'],core.TZ).strftime('%d.%m.%Y %H:%M')
    await screen(m,uid,f"Проверь задачу:\nВидео: {d['video']}\nАккаунт: @{d['account']}\nЗвук: {d['sound'] or 'без звука'}\nВремя: {due}\nОписание: {d['caption']}\nРежим: {'публикация' if ENABLED else 'только подготовка'}",[
        [('✅ Подтвердить задачу','submit')],[('✏️ Изменить описание','caption'),('🕒 Изменить время','timing')],HOME],step='review')

async def queue(m,uid):
    with core.db() as c: jobs=c.execute('SELECT * FROM jobs ORDER BY id DESC LIMIT 20').fetchall()
    rows=[[(f"#{j['id']} @{j['account']} · {STATUS.get(j['status'],j['status'])}",f"j{j['id']}")] for j in jobs]
    rows += [[('🔄 Обновить','queue')],HOME]
    await screen(m,uid,'Последние 20 задач:' if jobs else 'Очередь пуста.',rows,options={f"j{j['id']}":j['id'] for j in jobs})

async def job(m,uid,jid):
    with core.db() as c: j=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
    if not j: return await queue(m,uid)
    state(uid)['draft']={'jid':jid}
    rows=[]
    if j['status']=='queued': rows.append([('❌ Отменить','cancel_job')])
    if j['status']=='prepared':
        rows.append([('📥 Получить видео','get_job')])
        if ENABLED: rows.append([('📤 Разрешить публикацию','approve_job')])
    if j['status']=='review': rows.append([('✅ Подтвердить после проверки в TikTok','confirm_job')])
    rows += [[('⬅️ Очередь','queue')],HOME]
    due=datetime.fromtimestamp(j['due'],core.TZ).strftime('%d.%m.%Y %H:%M')
    await screen(m,uid,f"#{jid} · {STATUS.get(j['status'],j['status'])}\n@{j['account']}\n{due}\nЗвук: {j['sound'] or 'без звука'}\n{j['caption']}\n{j['detail'] or ''}",rows)

async def close_login(save=False):
    global login
    item=login
    if not item: return False
    login=None
    proc=item['proc']
    if proc.returncode is not None: return False
    try:
        if save:
            await asyncio.wait_for(proc.communicate(b'\n'),25)
            return proc.returncode==0
        os.killpg(proc.pid,signal.SIGTERM)
        await asyncio.wait_for(proc.wait(),5)
    except (asyncio.TimeoutError,ProcessLookupError,BrokenPipeError):
        if proc.returncode is None:
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            await proc.wait()
    return False

async def login_expiry(item):
    await asyncio.sleep(600)
    async with lock:
        if login is item: await close_login()

async def close():
    async with lock: await close_login()

async def preview(m,uid,vid):
    with core.db() as c: r=c.execute('SELECT path FROM videos WHERE id=?',(vid,)).fetchone()
    if not r: raise ValueError('Видео не найдено')
    dst=core.DATA/'ready'/f'{vid}-preview-{uuid.uuid4().hex[:8]}.mp4'
    await m.answer('Обрабатываю видео…')
    try:
        await asyncio.to_thread(core.render,Path(r[0]),dst)
        if dst.stat().st_size>49*1024*1024:
            await m.answer('Предпросмотр превышает лимит Telegram. Исходник сохранён.')
        else: await m.answer_video(FSInputFile(dst),caption='Предпросмотр 1080×1920')
    finally: dst.unlink(missing_ok=True)
    await video(m,uid,vid)

@router.message(Command('start','menu'))
async def start(m):
    if allowed(m.from_user,m.chat):
        async with lock: await home(m,m.from_user.id)

@router.callback_query(F.data.startswith('tm:'))
async def click(q):
    global login
    m=q.message
    if not m or not allowed(q.from_user,m.chat):
        await q.answer('Нет доступа',show_alert=True); return
    uid=q.from_user.id
    async with lock:
        s=state(uid); _,token,action=q.data.split(':',2)
        if token!=s['token']:
            await q.answer('Меню устарело. Открой /menu.',show_alert=True); return
        await q.answer()
        d=s['draft']; option=s['options'].get(action); step=s['step']
        try:
            if action=='home': await home(m,uid)
            elif action=='accounts': await accounts(m,uid)
            elif action=='add_account': await screen(m,uid,'Отправь имя своего аккаунта, например @myaccount.',[HOME],step='add_account')
            elif action=='videos': await videos(m,uid)
            elif action=='new': s['draft']={}; await videos(m,uid,True)
            elif action=='upload': await screen(m,uid,'Пришли видео или видеофайл до 20 МБ. Для больших файлов: помести их в /data/inbox и нажми импорт.',[[('📁 Импорт с сервера','import')],HOME],step='upload')
            elif action=='import': await screen(m,uid,'Отправь имя файла из /data/inbox, например video.mp4.',[HOME],step='import')
            elif action=='sounds': await sounds(m,uid)
            elif action=='edit_sounds': await screen(m,uid,'Отправь список разрешённых треков, каждый с новой строки (до 50).',[HOME],step='edit_sounds')
            elif action=='queue': await queue(m,uid)
            elif action in ('pause','resume'):
                with core.db() as c: c.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('paused','1' if action=='pause' else '0'))
                await m.answer('Очередь на паузе; текущая задача может завершиться.' if action=='pause' else 'Очередь продолжена.')
                await home(m,uid)
            elif action=='settings':
                await screen(m,uid,f'Часовой пояс: {core.TZ.key}\nПубликация: {"включена" if ENABLED else "выключена"}\nИзменение режима: PUBLISH_ENABLED в .env и пересоздание контейнера.\nVNC: только через SSH-туннель, порт 5900.',[HOME])
            elif action=='login_start':
                name=d['account']
                if login and login['proc'].returncode is not None: await close_login()
                if login: raise ValueError('Уже открыт вход. Заверши его или дождись 10 минут.')
                proc=await asyncio.create_subprocess_exec(sys.executable,'/app/login.py',name,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,start_new_session=True)
                login={'uid':uid,'account':name,'proc':proc}; asyncio.create_task(login_expiry(login))
                await m.answer('Браузер запускается. Подключись к VNC через SSH-туннель, войди и проверь имя профиля. Затем нажми «Сохранить вход». Сессия входа открыта до 10 минут.')
                await account(m,uid,name)
            elif action in ('login_save','login_cancel'):
                name=d['account']
                if not login or login['uid']!=uid or login['account']!=name: raise ValueError('Нет твоего активного входа.')
                saved=await close_login(action=='login_save')
                await m.answer('Сессия сохранена.' if saved else ('Вход закрыт.' if action=='login_cancel' else 'Не удалось сохранить вход. Проверь авторизацию и повтори.'))
                await account(m,uid,name)
            elif action=='preview': await preview(m,uid,d['video'])
            elif action=='video_post': await choose_account(m,uid)
            elif action=='silent' and step=='pick_sound':
                d['sound']=''; await timing(m,uid)
            elif action=='timing': await timing(m,uid)
            elif action in ('now','hour','day','custom_time') and step=='pick_time':
                if action=='custom_time': await screen(m,uid,'Отправь дату и время: ДД.ММ.ГГГГ ЧЧ:ММ',[HOME],step='custom_time')
                else:
                    d['due']=int(time.time())+{'now':0,'hour':3600,'day':86400}[action]
                    if 'caption' in d: await review(m,uid)
                    else: await screen(m,uid,'Отправь описание ролика (до 2000 символов).',[HOME],step='caption')
            elif action=='caption': await screen(m,uid,'Отправь описание ролика.',[HOME],step='caption')
            elif action=='submit' and step=='review':
                jid=core.enqueue(d['video'],d['account'],d['due'],d['caption'],d['sound'])
                await m.answer(f'Задача #{jid} добавлена.')
                await job(m,uid,jid)
            elif action in ('cancel_job','approve_job','confirm_job'):
                jid=d['jid']
                if action=='approve_job' and not ENABLED: raise ValueError('Публикация выключена в .env')
                old,new={'cancel_job':('queued','cancelled'),'approve_job':('prepared','queued'),'confirm_job':('review','confirmed')}[action]
                with core.db() as c: n=c.execute('UPDATE jobs SET status=?,detail=? WHERE id=? AND status=?',(new,'Проверено администратором' if new=='confirmed' else '',jid,old)).rowcount
                await m.answer('Готово.' if n else 'Статус уже изменился.')
                await job(m,uid,jid)
            elif action=='get_job':
                jid=d['jid']; path=core.DATA/'ready'/f'job-{jid}.mp4'
                if not path.is_file() or path.stat().st_size>49*1024*1024: raise ValueError('Файл недоступен или превышает лимит Telegram.')
                await m.answer_video(FSInputFile(path)); await job(m,uid,jid)
            elif option is not None:
                if step=='pick_video': d['video']=option; await choose_account(m,uid)
                elif step=='browse_video': await video(m,uid,option)
                elif step=='pick_account': d['account']=option; await sounds(m,uid,True)
                elif step=='pick_sound': d['sound']=option; await timing(m,uid)
                elif action.startswith('a'): await account(m,uid,option)
                elif action.startswith('j'): await job(m,uid,option)
            else: await home(m,uid)
        except (ValueError,KeyError) as e:
            await m.answer(f'Ошибка: {e}'); await home(m,uid)
        except Exception as e:
            await m.answer(f'Не удалось выполнить действие: {type(e).__name__}'); await home(m,uid)

@router.message(F.video | F.document)
async def upload(m):
    if not allowed(m.from_user,m.chat): return
    uid=m.from_user.id
    async with lock:
        f=m.video or m.document
        if m.document and not (f.mime_type or '').startswith('video/') and not (f.file_name or '').lower().endswith(('.mp4','.mov','.mkv')):
            await m.answer('Нужен видеофайл.'); return
        if (f.file_size or 0)>20*1024*1024:
            await screen(m,uid,'Файл больше 20 МБ. Используй импорт с сервера.',[[('📁 Импорт','import')],HOME]); return
        try:
            with tempfile.TemporaryDirectory(dir=core.DATA/'inbox') as tmp:
                p=Path(tmp)/'input.mp4'; await m.bot.download(f,destination=p)
                vid,new=await asyncio.to_thread(core.add_video,p)
            await m.answer('Видео сохранено.' if new else 'Такой исходник уже есть.')
            await video(m,uid,vid)
        except Exception as e:
            await m.answer(f'Ошибка загрузки: {type(e).__name__}'); await home(m,uid)

@router.message(F.text & ~F.text.startswith('/'))
async def input_text(m):
    if not allowed(m.from_user,m.chat): return
    uid=m.from_user.id
    async with lock:
        s=state(uid); step=s['step']; d=s['draft']; raw=m.text.strip()
        try:
            if step=='add_account':
                name=core.account_name(raw)
                with core.db() as c: c.execute('INSERT OR IGNORE INTO accounts VALUES (?)',(name,))
                await account(m,uid,name)
            elif step=='edit_sounds':
                names=list(dict.fromkeys(x.strip() for x in raw.splitlines() if x.strip()))
                if not names or len(names)>50 or any(len(x)>200 for x in names): raise ValueError('От 1 до 50 строк, до 200 символов каждая.')
                with core.db() as c:
                    c.execute('DELETE FROM sounds'); c.executemany('INSERT INTO sounds VALUES (?,?)',[(n,i) for i,n in enumerate(names,1)])
                await sounds(m,uid)
            elif step=='import':
                root=(core.DATA/'inbox').resolve(); path=(root/raw).resolve()
                if path.parent!=root or not path.is_file(): raise ValueError('Файл не найден в inbox.')
                vid,new=await asyncio.to_thread(core.add_video,path); await video(m,uid,vid)
            elif step=='custom_time':
                due=datetime.strptime(raw,'%d.%m.%Y %H:%M').replace(tzinfo=core.TZ)
                if due.timestamp()<time.time(): raise ValueError('Дата уже прошла.')
                d['due']=int(due.timestamp())
                if 'caption' in d: await review(m,uid)
                else: await screen(m,uid,'Отправь описание ролика.',[HOME],step='caption')
            elif step=='caption':
                if not raw or len(raw)>2000: raise ValueError('Описание: 1–2000 символов.')
                d['caption']=raw; await review(m,uid)
            else: await home(m,uid)
        except ValueError as e: await m.answer(f'{e}\nПопробуй ещё раз или вернись в меню.')
        except Exception as e: await m.answer(f'Ошибка: {type(e).__name__}'); await home(m,uid)
