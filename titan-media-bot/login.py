"""Interactive login through a local VNC desktop; never publishes."""
import json, os, sys, time
from playwright.sync_api import sync_playwright
from core import DATA, account_name, cookie_path

def main():
    name=account_name(sys.argv[1]); (DATA/'sessions').mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=False,args=['--disable-dev-shm-usage'])
        context=browser.new_context()
        page=context.new_page(); page.goto('https://www.tiktok.com/login',timeout=60000)
        print('Войди через VNC, проверь имя аккаунта в профиле. Затем Enter в терминале. Ctrl+C для отмены.',flush=True)
        input()
        cookies=context.cookies()
        if not any(c['name'] in ('sessionid','sessionid_ss','sid_tt') and c.get('value') for c in cookies):
            raise RuntimeError('Не найдена активная сессия TikTok')
        # Session cookies with expires=-1 are valid for the browser session;
        # leave untouched so upstream can request reauthentication if needed.
        dst=cookie_path(name); tmp=dst.with_suffix('.tmp'); tmp.write_text(json.dumps(cookies)); tmp.chmod(0o600); tmp.replace(dst)
        print(f'Сессия сохранена для {name}.')
        browser.close()
if __name__=='__main__': main()
