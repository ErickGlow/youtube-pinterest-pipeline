import os, time, socket, json, io, requests
from pathlib import Path
from datetime import datetime
from PIL import Image
import anthropic
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException

YOUTUBE_API_KEY    = os.environ["YOUTUBE_API_KEY"]
YOUTUBE_CHANNEL_ID = os.environ["YOUTUBE_CHANNEL_ID"]
ANTHROPIC_API_KEY  = os.environ["ANTHROPIC_API_KEY"]
CHROME_DEBUG_PORT  = "127.0.0.1:9111"
PINTEREST_URL      = "https://www.pinterest.com/pin-creation-tool/"
TEMP_IMG           = Path(os.environ.get("TEMP", ".")) / "temp_thumbnail.jpg"
PROGRESS_FILE      = Path(os.path.expanduser("~")) / "progress.json"
MAX_LONG_VIDEOS    = 100
MAX_SHORT_VIDEOS   = 1000
WAIT_SECONDS       = 20  # секунд ждать пока нажмёшь Publicar
WAIT               = 30


def load_progress():
    if PROGRESS_FILE.exists():
        return json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
    return {"published": [], "queue": [], "built": False}

def save_progress(p):
    PROGRESS_FILE.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")

def yt_get(url, params):
    params["key"] = YOUTUBE_API_KEY
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    return r.json()

def get_all_videos():
    print("  Получаем видео канала...")
    ch = yt_get("https://www.googleapis.com/youtube/v3/channels",
                {"id": YOUTUBE_CHANNEL_ID, "part": "contentDetails"})
    uploads_id = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    videos = []
    next_page = None
    while True:
        params = {"playlistId": uploads_id, "part": "snippet", "maxResults": 50}
        if next_page:
            params["pageToken"] = next_page
        data = yt_get("https://www.googleapis.com/youtube/v3/playlistItems", params)
        for item in data.get("items", []):
            s = item["snippet"]
            vid_id = s["resourceId"]["videoId"]
            videos.append({"id": vid_id, "title": s["title"],
                           "url": "https://www.youtube.com/watch?v=" + vid_id})
        next_page = data.get("nextPageToken")
        if not next_page:
            break
        time.sleep(0.3)
    print("  Найдено видео: " + str(len(videos)))
    print("  Получаем статистику...")
    for i in range(0, len(videos), 50):
        batch = videos[i:i+50]
        ids = ",".join(v["id"] for v in batch)
        stats = yt_get("https://www.googleapis.com/youtube/v3/videos",
                       {"id": ids, "part": "statistics,contentDetails"})
        stat_map = {s["id"]: s for s in stats.get("items", [])}
        for v in batch:
            info = stat_map.get(v["id"], {})
            v["views"] = int(info.get("statistics", {}).get("viewCount", 0))
            duration = info.get("contentDetails", {}).get("duration", "PT0S")
            v["is_short"] = _is_short(duration, v["title"])
        time.sleep(0.3)
    return videos

def _is_short(duration, title):
    import re
    if "#short" in title.lower():
        return True
    h = int((re.search(r'(\d+)H', duration) or [0,0])[1])
    m = int((re.search(r'(\d+)M', duration) or [0,0])[1])
    s = int((re.search(r'(\d+)S', duration) or [0,0])[1])
    return h*3600 + m*60 + s <= 60

def build_queue(progress):
    print("Строим очередь...")
    all_videos = get_all_videos()
    longs  = sorted([v for v in all_videos if not v["is_short"]],
                    key=lambda x: x["views"], reverse=True)[:MAX_LONG_VIDEOS]
    shorts = sorted([v for v in all_videos if v["is_short"]],
                    key=lambda x: x["views"], reverse=True)[:MAX_SHORT_VIDEOS]
    print("  Длинных: " + str(len(longs)) + " | Shorts: " + str(len(shorts)))
    queue = []
    li, si = 0, 0
    while li < len(longs) or si < len(shorts):
        if li < len(longs):
            queue.append(longs[li]); li += 1
        if si < len(shorts):
            queue.append(shorts[si]); si += 1
    published = set(progress.get("published", []))
    queue = [v for v in queue if v["id"] not in published]
    print("  Осталось: " + str(len(queue)))
    return queue

def download_and_crop(video_id):
    img_bytes = None
    for q in ("maxresdefault", "sddefault", "hqdefault"):
        r = requests.get("https://img.youtube.com/vi/" + video_id + "/" + q + ".jpg", timeout=10)
        if r.status_code == 200 and len(r.content) > 5000:
            img_bytes = r.content
            break
    if not img_bytes:
        raise RuntimeError("Нет превью для " + video_id)
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    w, h = img.size
    if w/h > 2/3:
        nw = int(h*2/3)
        img = img.crop(((w-nw)//2, 0, (w-nw)//2+nw, h))
    else:
        nh = int(w*3/2)
        img = img.crop((0, (h-nh)//2, w, (h-nh)//2+nh))
    img = img.resize((1000, 1500), Image.LANCZOS)
    img.save(TEMP_IMG, "JPEG", quality=95)
    return TEMP_IMG

def generate_description(title, url):
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    msg = client.messages.create(
        model="claude-haiku-4-5-20251001", max_tokens=400,
        messages=[{"role": "user", "content": (
            "Video YouTube Colombia: '" + title + "'\nURL: " + url + "\n\n"
            "Genera para Pinterest en espanol:\n"
            "1. TITULO: max 100 chars, viral, sin emojis compuestos\n"
            "2. DESCRIPCION: 2-3 oraciones + hashtags Colombia + URL al final\n"
            "Responde SOLO JSON sin markdown:\n"
            '{"titulo": "...", "descripcion": "..."}'
        )}]
    )
    text = "".join(b.text for b in msg.content if hasattr(b, "text")).strip()
    if "```" in text:
        text = text.split("```")[1].lstrip("json").strip()
    return json.loads(text)

def connect_chrome():
    host, port = CHROME_DEBUG_PORT.split(":")
    try:
        with socket.create_connection((host, int(port)), timeout=2):
            pass
    except (ConnectionRefusedError, OSError):
        print("ERROR: запусти Chrome в CMD:")
        print('"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" --remote-debugging-port=9111 --user-data-dir="C:\\chrome_debug" --no-sandbox')
        raise SystemExit(1)
    opts = Options()
    opts.add_experimental_option("debuggerAddress", CHROME_DEBUG_PORT)
    from webdriver_manager.chrome import ChromeDriverManager
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
    return driver

def upload_image(driver, path):
    driver.get(PINTEREST_URL)
    time.sleep(4)
    driver.execute_script(
        "document.querySelectorAll('input[type=\"file\"]').forEach(function(el){"
        "el.style.cssText='display:block!important;visibility:visible!important;"
        "opacity:1!important;position:fixed!important;top:0!important;left:0!important;"
        "width:1px!important;height:1px!important;';});"
    )
    time.sleep(0.5)
    fi = WebDriverWait(driver, WAIT).until(
        EC.presence_of_element_located((By.XPATH, "//input[@type='file']")))
    fi.send_keys(str(path.resolve()))
    time.sleep(4)

def fill_title(driver, text):
    try:
        el = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.ID, "storyboard-selector-title")))
        driver.execute_script(
            "var el=arguments[0],text=arguments[1];"
            "var setter=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value');"
            "if(setter&&setter.set){setter.set.call(el,text);}else{el.value=text;}"
            "['input','change'].forEach(function(e){el.dispatchEvent(new Event(e,{bubbles:true}));});",
            el, text)
        print("  Titulo: OK")
    except TimeoutException:
        print("  WARN: Titulo no encontrado")

def fill_description(driver, text):
    try:
        els = driver.find_elements(By.XPATH, "//div[@contenteditable='true']")
        if els:
            driver.execute_script(
                "var el=arguments[0],text=arguments[1];"
                "el.focus();el.innerText=text;"
                "['input','change'].forEach(function(e){el.dispatchEvent(new Event(e,{bubbles:true}));});",
                els[0], text)
            print("  Descripcion: OK")
    except Exception as e:
        print("  WARN Descripcion: " + str(e))

def fill_link(driver, url):
    try:
        el = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.ID, "WebsiteField")))
        ActionChains(driver).move_to_element(el).click().perform()
        time.sleep(0.3)
        driver.execute_script("arguments[0].value='';", el)
        el.send_keys(Keys.CONTROL + "a")
        el.send_keys(Keys.DELETE)
        time.sleep(0.2)
        el.send_keys(url)
        time.sleep(0.3)
        val = el.get_attribute("value") or ""
        if not val.startswith("http"):
            driver.execute_script("arguments[0].value='';", el)
            el.send_keys(url)
            val = el.get_attribute("value") or ""
        print("  Enlace: OK (" + val[:40] + ")")
    except TimeoutException:
        print("  WARN: Enlace no encontrado")

def post_one(driver, video):
    print("  " + video["title"][:70])
    print("  Просмотров: " + str(video["views"]) + " | " + ("Short" if video["is_short"] else "Long"))
    try:
        img_path = download_and_crop(video["id"])
        result = generate_description(video["title"], video["url"])
        titulo = result["titulo"]
        descripcion = result["descripcion"]
        print("  Titulo gen: " + titulo[:60])
        upload_image(driver, img_path)
        fill_title(driver, titulo)
        driver.execute_script("window.scrollBy(0, 200);")
        time.sleep(0.5)
        fill_description(driver, descripcion)
        fill_link(driver, video["url"])
        time.sleep(2)
        driver.execute_script("window.scrollTo(0, 0);")
        time.sleep(1)
        print("  >>> НАЖМИ Publicar в браузере! <<<")
        answer = input("  Нажми Enter ПОСЛЕ публикации (или 'skip' + Enter, чтобы пропустить это видео без публикации): ").strip().lower()
        if answer == "skip":
            print("  Пропущено без публикации.")
            if TEMP_IMG.exists():
                TEMP_IMG.unlink()
            return False
        print("  Подтверждено, переходим к следующему!")
        if TEMP_IMG.exists():
            TEMP_IMG.unlink()
        return True
    except Exception as e:
        print("  ERROR: " + str(e))
        return False

def main():
    print("=" * 50)
    print("  Pinterest Mass Poster")
    print("  " + datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("=" * 50)

    progress = load_progress()

    # Очередь пересчитывается заново при КАЖДОМ запуске (а не один раз и
    # навсегда) — это гарантирует, что новые видео, залитые на канал после
    # прошлого запуска, тоже попадут в очередь, без ручного сброса progress.json.
    progress["queue"] = build_queue(progress)
    progress["published"] = progress.get("published", [])
    save_progress(progress)
    print("Очередь пересчитана: " + str(PROGRESS_FILE))

    queue = progress["queue"]
    if not queue:
        print("Все видео опубликованы!")
        return

    total_published = len(progress.get("published", []))
    total_queue = len(queue) + total_published
    print("Прогресс: " + str(total_published) + "/" + str(total_queue))
    print("Осталось: " + str(len(queue)) + " пинов")
    print("Ждём " + str(WAIT_SECONDS) + " сек на каждый пин для нажатия Publicar")

    print("Подключаемся к Chrome...")
    driver = connect_chrome()
    print("Подключено: " + driver.title)

    published_this_run = 0
    for i, video in enumerate(queue):
        print("")
        print("[" + str(total_published + i + 1) + "/" + str(total_queue) + "] Публикуем пин...")
        try:
            driver.title
        except Exception:
            print("  Chrome потерян, переподключаемся...")
            try:
                driver = connect_chrome()
            except Exception as e:
                print("  Не удалось: " + str(e))
                break
        try:
            success = post_one(driver, video)
        except Exception as e:
            print("  ERROR: " + str(e))
            success = False
        if success:
            progress["published"].append(video["id"])
            progress["queue"] = queue[i+1:]
            save_progress(progress)
            published_this_run += 1

    print("")
    print("=" * 50)
    print("  Опубликовано за сессию: " + str(published_this_run))
    print("  Всего: " + str(len(progress["published"])) + "/" + str(total_queue))
    print("=" * 50)

if __name__ == "__main__":
    main()