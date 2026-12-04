import asyncio, json, logging, os, signal, sys, tempfile, uuid
from pathlib import Path
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.types import Message, FSInputFile
import core
import ui

log=logging.getLogger('titan')
router=Router()
ADMINS={int(x.strip()) for x in os.environ['ADMIN_IDS'].split(',') if x.strip()}
if not ADMINS: raise RuntimeError('ADMIN_IDS is empty')
ENABLED=os.getenv('PUBLISH_ENABLED','0')=='1'

def ok(m): return m.chat.type=='private' and m.from_user and m.from_user.id in ADMINS

def args(m): return (m.text or '').partition(' ')[2].strip()

HELP='''TITAN MEDIA BOT
Пришли видео (до 20 МБ) — получишь ID.
/account NAME — добавить свой аккаунт
/accounts — список и наличие сессий
/sounds Трек — исполнитель | Второй трек — исполнитель — список разрешённых звуков, по порядку популярности
/sounds — текущий список
/videos — исходники
/preview ID — посмотреть обработанный ролик
/post ID ACCOUNT now | SOUND | ОПИСАНИЕ
/post ID ACCOUNT 2026-12-05_18:30 | auto | ОПИСАНИЕ
SOUND = auto (первый из списка), - (без звука) или название трека.
/queue — очередь и статусы
/cancel ID — отменить ожидающую задачу
/pause — остановить очередь
/resume — продолжить
/import FILE.mp4 — файл из /data/inbox (для видео >20 МБ)
/approve ID — отправить подготовленный ролик в очередь (если публикация включена)
/confirm ID — отметить публикацию после проверки в TikTok
Время: Europe/Moscow (либо TZ из .env).'''

@router.message(Command('start','help'))
async def start(m:Message):
    if ok(m): await m.answer(HELP+f'\nРежим публикации: {"включён" if ENABLED else "только подготовка"}')

@router.message(Command('account'))
async def add_account(m):
    if not ok(m): return
    try:
        name=core.account_name(args(m))
        with core.db() as c: c.execute('INSERT OR IGNORE INTO accounts VALUES (?)',(name,))
        await m.answer(f'Добавлен {name}. Вход на сервере: docker compose exec titan-media python /app/login.py {name}')
    except ValueError as e: await m.answer(str(e))

@router.message(Command('accounts'))
async def accounts(m):
    if not ok(m): return
    with core.db() as c: rows=c.execute('SELECT name FROM accounts ORDER BY name').fetchall()
    await m.answer('\n'.join(f'{r[0]} — {"сессия сохранена" if core.cookie_path(r[0]).exists() else "нужен вход"}' for r in rows)[:3900] or 'Нет аккаунтов')

@router.message(Command('sounds'))
async def sounds(m):
    if not ok(m): return
    raw=args(m)
    with core.db() as c:
        if raw:
            names=list(dict.fromkeys(x.strip() for x in raw.split('|') if x.strip()))
            if not names or len(names)>50 or any(len(x)>200 for x in names):
                await m.answer('Укажи до 50 названий через |'); return
            c.execute('DELETE FROM sounds'); c.executemany('INSERT INTO sounds VALUES (?,?)',[(n,i) for i,n in enumerate(names,1)])
        rows=c.execute('SELECT rank,name FROM sounds ORDER BY rank').fetchall()
    await m.answer('\n'.join(f'{r[0]}. {r[1]}' for r in rows)[:3900] or 'Список пуст. Creative Center: https://ads.tiktok.com/business/creativecenter/')

@router.message(F.video | F.document)
async def receive(m):
    if not ok(m): return
    file=m.video or m.document
    if m.document and not (file.mime_type or '').startswith('video/') and not (file.file_name or '').lower().endswith(('.mp4','.mov','.mkv')): return
    if (file.file_size or 0)>20*1024*1024: await m.answer('Больше 20 МБ: скопируй файл в /data/inbox и используй /import'); return
    try:
        with tempfile.TemporaryDirectory(dir=core.DATA/'inbox') as d:
            p=Path(d)/'input.mp4'; await m.bot.download(file,destination=p)
            vid,new=await asyncio.to_thread(core.add_video,p)
        await m.answer(f'Видео: {vid}'+(' (сохранено)' if new else ' (уже было)')+f'\n/preview {vid}')
    except Exception as e: await m.answer(f'Не удалось принять файл: {type(e).__name__}')

@router.message(Command('import'))
async def import_video(m):
    if not ok(m): return
    try:
        root=(core.DATA/'inbox').resolve(); path=(root/args(m)).resolve()
        if path.parent!=root or not path.is_file(): raise ValueError('Файл не найден в inbox')
        vid,new=await asyncio.to_thread(core.add_video,path)
        await m.answer(f'Видео: {vid} ({"новое" if new else "дубликат"})')
    except Exception as e: await m.answer(f'Ошибка импорта: {e}')

@router.message(Command('videos'))
async def videos(m):
    if not ok(m): return
    with core.db() as c: rows=c.execute('SELECT id FROM videos ORDER BY rowid DESC LIMIT 30').fetchall()
    await m.answer('\n'.join(r[0] for r in rows) or 'Нет видео')

@router.message(Command('preview'))
async def preview(m):
    if not ok(m): return
    with core.db() as c: r=c.execute('SELECT * FROM videos WHERE id=?',(args(m),)).fetchone()
    if not r: await m.answer('Видео не найдено'); return
    try:
        dst=core.DATA/'ready'/f'{r["id"]}-preview-{uuid.uuid4().hex[:8]}.mp4'
        await asyncio.to_thread(core.render,Path(r['path']),dst)
        if dst.stat().st_size>49*1024*1024: await m.answer(f'Файл сохранён: {dst}. Размер превышает лимит Telegram.'); return
        await m.answer_video(FSInputFile(dst),caption='Предпросмотр 1080×1920, без исходного звука')
    except Exception as e: await m.answer(f'Ошибка рендера: {type(e).__name__}')

@router.message(Command('post'))
async def post(m):
    if not ok(m): return
    try:
        head,sound,caption=[x.strip() for x in args(m).split('|',2)]
        video,account,when=head.split()
        jid=core.enqueue(video,account,core.parse_due(when),caption,'' if sound=='-' else sound)
        await m.answer(f'Задача #{jid} добавлена. '+('Публикация по расписанию.' if ENABLED else 'Будет только подготовлен файл.'))
    except ValueError as e: await m.answer(f'Ошибка: {e}\nФормат: /post ID ACCOUNT now | auto | Описание')

@router.message(Command('queue'))
async def queue(m):
    if not ok(m): return
    from datetime import datetime
    with core.db() as c: rows=c.execute('SELECT * FROM jobs ORDER BY id DESC LIMIT 20').fetchall()
    await m.answer('\n'.join(f'#{r["id"]} @{r["account"]} {r["status"]} {datetime.fromtimestamp(r["due"],core.TZ):%d.%m %H:%M}\n{r["detail"][:100]}' for r in rows)[:3900] or 'Очередь пуста')

@router.message(Command('cancel','confirm','approve'))
async def change(m):
    if not ok(m): return
    try: jid=int(args(m))
    except ValueError: await m.answer('Укажи числовой ID'); return
    cmd=m.text.split()[0].split('@')[0]
    if cmd=='/approve' and not ENABLED:
        await m.answer('Сначала включи PUBLISH_ENABLED=1 и пересоздай контейнер'); return
    with core.db() as c:
        if cmd=='/approve': n=c.execute("UPDATE jobs SET status='queued',detail='' WHERE id=? AND status='prepared'",(jid,)).rowcount
        elif cmd=='/confirm': n=c.execute("UPDATE jobs SET status='confirmed',detail='Verified by administrator' WHERE id=? AND status='review'",(jid,)).rowcount
        else: n=c.execute("UPDATE jobs SET status='cancelled' WHERE id=? AND status='queued'",(jid,)).rowcount
    await m.answer('Готово' if n else 'Статус задачи не позволяет выполнить операцию')

@router.message(Command('pause','resume'))
async def pause(m):
    if not ok(m): return
    v='1' if m.text.split()[0].split('@')[0]=='/pause' else '0'
    with core.db() as c: c.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('paused',v))
    await m.answer('Очередь на паузе (текущая задача может завершиться)' if v=='1' else 'Очередь продолжена')

async def notify(bot,text):
    for uid in ADMINS:
        try: await bot.send_message(uid,text)
        except Exception: log.warning('Could not send admin notification')

async def worker(bot):
    while True:
        j=core.claim()
        if not j: await asyncio.sleep(4); continue
        jid=j['id']; dst=core.DATA/'ready'/f'job-{jid}.mp4'
        try:
            await asyncio.to_thread(core.render,Path(j['path']),dst)
            if not ENABLED:
                core.finish(jid,'prepared',str(dst)); await notify(bot,f'#{jid} подготовлен: {dst}'); continue
            j['rendered']=str(dst)
            proc=await asyncio.create_subprocess_exec(sys.executable,'/app/publish.py',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT,start_new_session=True)
            try:
                out,_=await asyncio.wait_for(proc.communicate(json.dumps(j).encode()),int(os.getenv('UPLOAD_TIMEOUT','600')))
            except (asyncio.TimeoutError, asyncio.CancelledError):
                try: os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                await proc.wait(); raise
            # Never auto-retry a job that may have reached TikTok.
            detail='Uploader completed; check TikTok' if proc.returncode==0 and b'TITAN_RESULT=' in out else f'Uploader failed (exit {proc.returncode}); check TikTok'
            core.finish(jid,'review',detail)
            await notify(bot,f'#{jid} @{j["account"]}: {detail}. Открой «Очередь» и подтверди после проверки.')
        except asyncio.CancelledError:
            core.finish(jid,'review','Interrupted; check TikTok'); raise
        except Exception as e:
            core.finish(jid,'review',f'{type(e).__name__}: check before retry'); await notify(bot,f'#{jid}: ошибка {type(e).__name__}; повтор отключён.')

async def main():
    logging.basicConfig(level=logging.INFO)
    core.init(); bot=Bot(os.environ['BOT_TOKEN']); dp=Dispatcher(); dp.include_router(ui.router); dp.include_router(router)
    task=asyncio.create_task(worker(bot))
    try: await dp.start_polling(bot)
    finally:
        task.cancel(); await asyncio.gather(task,return_exceptions=True); await ui.close(); await bot.session.close()
if __name__=='__main__': asyncio.run(main())
