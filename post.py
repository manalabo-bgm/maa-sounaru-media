"""その日の回を Instagram（リール）と Threads に、予定の時刻（schedule.json の time・日本時間）以降に1回ずつ投稿する。1日に何本でもよい。

GitHub Actions の定時実行は数時間遅れることがある（12/18・12/19 は5〜6時間遅れ）。そこで朝から夜まで何度も呼び、
予定の2時間より前なら何もせず終わる／2時間以内ならその時刻まで待つ／過ぎていればすぐ投稿、とする。

  python post.py                 # 今日（日本時間）の回を投稿
  python post.py --dry           # 入れ物（コンテナ）を作って処理完了まで待つだけ。公開しない
  python post.py --date 2026-12-21 --only threads

- schedule.json の enabled が false の間は、--dry 以外は何もしない。
- posted.json に投稿済みを記録し、さらに投稿の直前にアカウント側の最近の投稿も見て、同じ回を二度は投稿しない。
- トークンは環境変数 IG_ACCESS_TOKEN / THREADS_ACCESS_TOKEN（GitHub Secrets）。画面には出さない。
"""
import argparse, datetime as dt, json, os, sys, time, urllib.parse, urllib.request, urllib.error

IG_USER_ID = "17841480620733549"          # maa_sounaru
IG_API = "https://graph.facebook.com/v21.0"
TH_API = "https://graph.threads.net/v1.0"
REPO = os.environ.get("GITHUB_REPOSITORY", "manalabo-bgm/maa-sounaru-media")
HERE = os.path.dirname(os.path.abspath(__file__))
JST = dt.timezone(dt.timedelta(hours=9))


def call(method, url, token, params=None):
    data = None
    params = dict(params or {})
    if method == "GET":
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params) if params else ""
    else:
        data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e).get("error", {})
            msg = err.get("message") if isinstance(err, dict) else str(err)
        except Exception:
            msg = ""
        raise RuntimeError(f"HTTP {e.code}: {msg}") from None


def already(name, item):
    """同じ回が最近の投稿にあればそのIDを返す（記録に失敗した後の二重投稿を防ぐ）。読めない時は例外＝投稿しない"""
    if name == "ig":
        url, key, text, tok = f"{IG_API}/{IG_USER_ID}/media", "caption", item["ig_caption"], os.environ["IG_ACCESS_TOKEN"]
    else:
        url, key, text, tok = f"{TH_API}/me/threads", "text", item["threads_text"], os.environ["THREADS_ACCESS_TOKEN"]
    head = text.split("\n")[0].strip()
    for m in call("GET", url, tok, {"fields": "id," + key, "limit": 15})["data"]:
        if (m.get(key) or "").split("\n")[0].strip() == head:
            return m["id"]
    return None


def wait(get_status, label):
    for _ in range(60):                       # 最大10分
        st = get_status()
        if st in ("FINISHED", "PUBLISHED"):
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"{label}: 処理に失敗（{st}）")
        time.sleep(10)
    raise RuntimeError(f"{label}: 10分たっても処理が終わらない")


def post_ig(item, url, dry):
    tok = os.environ["IG_ACCESS_TOKEN"]
    c = call("POST", f"{IG_API}/{IG_USER_ID}/media", tok, dict(
        media_type="REELS", video_url=url, caption=item["ig_caption"], share_to_feed="true"))["id"]
    wait(lambda: call("GET", f"{IG_API}/{c}", tok, {"fields": "status_code"}).get("status_code"), "Instagram")
    if dry:
        return "dry:" + c
    return call("POST", f"{IG_API}/{IG_USER_ID}/media_publish", tok, {"creation_id": c})["id"]


def post_threads(item, url, dry):
    tok = os.environ["THREADS_ACCESS_TOKEN"]
    if item.get("kind") == "text":     # 文章だけの投稿（Threads のみ）
        p = dict(media_type="TEXT", text=item["threads_text"])
    else:
        p = dict(media_type="VIDEO", video_url=url, text=item["threads_text"])
    c = call("POST", f"{TH_API}/me/threads", tok, p)["id"]
    def st():
        r = call("GET", f"{TH_API}/{c}", tok, {"fields": "status,error_message"})
        if r.get("error_message"):
            print("  Threads:", r["error_message"])
        return r.get("status")
    wait(st, "Threads")
    if dry:
        return "dry:" + c
    return call("POST", f"{TH_API}/me/threads_publish", tok, {"creation_id": c})["id"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--only", choices=["ig", "threads"])
    ap.add_argument("--force", action="store_true", help="予定の時刻より前でも投稿する")
    a = ap.parse_args()

    now = dt.datetime.now(JST)
    date = a.date or now.strftime("%Y-%m-%d")
    sched = json.load(open(os.path.join(HERE, "schedule.json"), encoding="utf-8"))
    if not sched.get("enabled") and not a.dry:
        print("enabled=false のため投稿しない"); return
    items = sorted((x for x in sched["items"] if x["date"] == date), key=lambda x: x["time"])
    if not items:
        print(f"{date} の予定なし"); return
    if not a.dry and not a.force and date != now.strftime("%Y-%m-%d"):
        print("今日の回ではないので投稿しない（--force で上書き）"); return

    log_path = os.path.join(HERE, "posted.json")
    log = json.load(open(log_path, encoding="utf-8")) if os.path.exists(log_path) else {}
    t0 = time.time()
    failed = False
    for item in items:
        names = [n for n in (("threads",) if item.get("kind") == "text" else ("ig", "threads")) if a.only in (None, n)]
        if not names:
            continue
        slot = f"{date} {item['time']}"
        done = log.setdefault(slot, {})
        if not a.dry and all(done.get(n) for n in names):
            print(f"{slot}: 投稿済み"); continue
        if not a.dry and not a.force:
            now = dt.datetime.now(JST)
            h, m = map(int, item["time"].split(":"))
            left = (now.replace(hour=h, minute=m, second=0, microsecond=0) - now).total_seconds()
            if left > 5 * 3600:   # 定時実行は来る時刻が読めないので、5時間前までに来たら待つ
                print(f"{slot}: まだ先なので終わる（あとの実行が投稿する）"); break
            if time.time() - t0 + left > 5.3 * 3600:   # workflow の上限（340分）までに終わらない待ちはしない
                print(f"{slot}: この実行では待ちきれないので終わる（あとの実行が投稿する）"); break
            if left > 0:
                print(f"{slot}: {int(left // 60)} 分待つ", flush=True); time.sleep(left + 1)
        url = f"https://raw.githubusercontent.com/{REPO}/main/{item['video']}" if item.get("video") else None
        for name in names:
            fn = post_ig if name == "ig" else post_threads
            if done.get(name) and not a.dry:
                print(f"{name}: 投稿済み（{done[name]}）"); continue
            try:
                pid = already(name, item)
                if pid and not a.dry:
                    print(f"{name}: アカウントに投稿済み（{pid}）")
                else:
                    pid = fn(item, url, a.dry)
                    print(f"{slot} {name}: {'試運転OK' if a.dry else '投稿'} {pid}")
                if not a.dry:
                    done[name] = pid
                    json.dump(log, open(log_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            except Exception as e:
                failed = True
                print(f"{slot} {name}: 失敗 {e}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
