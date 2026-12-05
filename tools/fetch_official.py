#!/usr/bin/env python3
"""公式サイト boatrace.jp のHTMLを直接パースして、parse_data.py 用のmdを生成する。

GitHub Actions 上では Akamai を通過できる（2026-12-05 実測で全ページ200）。
使い方:
  fetch_official.py samples <サンプルdir>            … ローカルサンプルで戸田8Rのmdを出力（検証用）
  fetch_official.py cycle --repo <repoパス>          … 1サイクル分を取得してmdを書き、parse+commit する
"""
import argparse, json, os, re, subprocess, sys, time
import urllib.request, urllib.error
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))
BASE = "https://www.boatrace.jp/owpc/pc/race"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

JCD_NAME = {"01": "桐生", "02": "戸田", "03": "江戸川", "04": "平和島", "05": "多摩川",
            "06": "浜名湖", "07": "蒲郡", "08": "常滑", "09": "津", "10": "三国",
            "11": "びわこ", "12": "住之江", "13": "尼崎", "14": "鳴門", "15": "丸亀",
            "16": "児島", "17": "宮島", "18": "徳山", "19": "下関", "20": "若松",
            "21": "芦屋", "22": "福岡", "23": "唐津", "24": "大村"}

FW = str.maketrans("０１２３４５６７８９", "0123456789")

def fw(s):
    return s.translate(FW) if s else s

def clean(s):
    return re.sub(r"\s+", " ", (s or "").replace("　", " ")).strip()

# ---------------- HTML parsers ----------------

def parse_index(html):
    """開催場一覧: [{jcd, title(大会名フル), nextRno}]"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    venues = {}
    for a in soup.find_all("a", href=re.compile(r"raceindex\?jcd=")):
        m = re.search(r"jcd=(\d{2})", a["href"])
        if not m:
            continue
        jcd = m.group(1)
        base_title = clean(a.get_text())
        if not base_title or jcd in venues:
            continue
        tr = a.find_parent("tr")
        row_text = clean(tr.get_text(" ")) if tr else ""
        day = ""
        dm = re.search(r"(初日|最終日|[０-９\d]+日目)", row_text)
        if dm:
            day = fw(dm.group(1))
        title = f"{base_title}（{day}）" if day else base_title
        nm = re.search(r"(\d{1,2})R以降発売中|(\d{1,2})R発売中|発売締切.*?(\d{1,2})R", row_text)
        venues[jcd] = {"jcd": jcd, "name": JCD_NAME.get(jcd, jcd), "title": title}
    return venues

def parse_deadlines(html):
    """ページ内の「締切予定時刻」行から12レース分の締切 HH:MM を取り出す（出走表・レース一覧の両対応）"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if not cells:
            continue
        if "締切予定時刻" not in clean(cells[0].get_text()):
            continue
        out = []
        for c in cells[1:]:
            t = clean(c.get_text())
            if re.match(r"^\d{1,2}:\d{2}$", t):
                out.append(t)
        if out:
            return out
    return []

def parse_raceindex_deadlines(html):
    """レース一覧ページの各行（NR | HH:MM | …）から締切を取り出す"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    out = {}
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        m = re.match(r"^(\d{1,2})R$", clean(cells[0].get_text()))
        t = clean(cells[1].get_text())
        if m and re.match(r"^\d{1,2}:\d{2}$", t):
            out[int(m.group(1))] = t
    return [out[k] for k in sorted(out)]

def _session_values(tbody):
    rows = tbody.find_all("tr")
    if len(rows) < 4:
        return []
    cells = rows[3].find_all(["td", "th"])
    out = []
    for c in cells:
        t = fw(clean(c.get_text()))
        if t:
            out.append(t)
    return out

def parse_racelist(html):
    """出走表: {raceName, distance, deadlines[12], racers[6]}"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    race_name, distance = "", ""
    for h3 in soup.find_all("h3"):
        t = clean(h3.get_text())
        m = re.match(r"^(\S+)\s+(\d+)m$", t)
        if m:
            race_name, distance = m.group(1), f"H{m.group(2)}m"
            break
    tbs = soup.find_all("tbody")
    deadlines = parse_deadlines(html)
    racers = []
    for tb in tbs[1:7]:
        rows = tb.find_all("tr")
        if not rows:
            continue
        cells = rows[0].find_all(["td", "th"])
        if len(cells) < 8:
            continue
        waku_txt = fw(clean(cells[0].get_text()))
        if not re.match(r"^[1-6]$", waku_txt):
            continue
        waku = int(waku_txt)
        info = clean(cells[2].get_text())
        m = re.match(r"(\d{4})\s*/\s*([AB]\d)\s+(.+?)\s+(\S+)/(\S+)\s+(\d+)歳/([\d.]+)kg", info)
        if not m:
            continue
        reg, klass, name, branch, birth, age, weight = m.groups()
        name = name.replace(" ", "")
        flst = clean(cells[3].get_text())
        fm = re.match(r"F(\d)\s+L(\d)\s+([\d.]+|―|-)", flst)
        f, l, st = (fm.group(1), fm.group(2), fm.group(3)) if fm else ("0", "0", "―")
        if not re.match(r"^[\d.]+$", st):
            st = "―"
        def trio(cell):
            parts = clean(cell.get_text()).split()
            return parts
        zk = trio(cells[4]); tc = trio(cells[5]); mo = trio(cells[6]); bo = trio(cells[7])
        racers.append({
            "waku": waku, "name": name, "regNo": reg, "class": klass,
            "branch": f"{branch}/{birth}", "age": int(age), "weightKg": int(float(weight)),
            "f": int(f), "l": int(l), "st": st,
            "zenkoku": (zk[0], zk[1]), "touchi": (tc[0], tc[1]),
            "motor": (mo[0], mo[1]), "boat": (bo[0], bo[1]),
            "session": _session_values(tb)})
    return {"raceName": race_name, "distance": distance, "deadlines": deadlines, "racers": racers}

def parse_beforeinfo(html):
    """直前情報: {weather, exh: {waku: {tenji, tilt, course, st}}}
    構造（2026-12-05に実HTMLで確定）:
    - 展示タイム・チルト: メイン表の各艇tbody行0のセル[4]/[5]（＝展示航走の値、正しい）
    - 展示ST・進入コース: 「スタート展示」表から読む。行の並び順＝コース1〜6。
      各行の table1_boatImage1Number（class is-typeN）が枠番、table1_boatImage1Time がST。
    - 注意: メイン表の「進入」「ST」行は「前走成績」列の前走値（前走の進入コース・ST）であり、
      展示値ではない。以前はここを展示ST/進入として読んでいた誤り（2026-12-05修正）。
      前走の進入は重複しうる（公式ページ自体が 3,3,3 と表示する）が、それは前走の話。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    text = clean(soup.get_text(" "))
    weather = None
    tm = re.search(r"気温\s*([\d.]+)℃", text)
    wm = re.search(r"風速\s*(\d+)m", text)
    sm = re.search(r"水温\s*([\d.]+)℃", text)
    hm = re.search(r"波高\s*(\d+)cm", text)
    cm = re.search(r"(晴れ|晴|曇り|曇|雨|雪)", text)
    if tm and wm and sm and hm:
        cond = cm.group(1) if cm else ""
        weather = f"気温{tm.group(1)}℃ {cond} 風速{wm.group(1)}m 水温{sm.group(1)}℃ 波高{hm.group(1)}cm".replace("  ", " ")
    exh = {}
    tbs = soup.find_all("tbody")
    # 1) メイン表: 展示タイム・チルトのみ読む（行1/行2は前走成績なので使わない）
    for tb in tbs[1:]:
        rows = tb.find_all("tr")
        if len(rows) < 3:
            continue
        cells = rows[0].find_all(["td", "th"])
        if len(cells) < 6:
            continue
        waku_t = fw(clean(cells[0].get_text()))
        if not re.match(r"^[1-6]$", waku_t):
            continue
        tenji = clean(cells[4].get_text())
        tilt = clean(cells[5].get_text())
        exh[int(waku_t)] = {"tenji": tenji, "tilt": tilt, "course": "", "st": ""}
    # 2) スタート展示表: 行の並び順＝コース1〜6。各行のNumberが枠番、Timeが展示ST
    for tb in tbs:
        parent = tb.find_parent("table")
        if parent is None or "スタート展示" not in parent.get_text():
            continue
        for i, row in enumerate(tb.find_all("tr")):
            num = row.find("span", class_=re.compile(r"table1_boatImage1Number"))
            tim = row.find("span", class_=re.compile(r"table1_boatImage1Time"))
            if not num or not tim:
                continue
            m = re.search(r"is-type([1-6])", " ".join(num.get("class", [])))
            if not m:
                continue
            waku = int(m.group(1))
            st = clean(tim.get_text())
            if st.startswith("."):
                st = "0" + st
            # コース番号は行の先頭セル（「コース ST」）から読む。欠場艇があると
            # 行番号+1 ≠ コースになるため行順に頼ってはならない（2026-12-05 徳山11Rで
            # 5枠・6枠の進入を 4・5 と誤読した）。Number span は枠番、Time span が展示ST。
            rowtxt = clean(row.get_text(" "))
            cm = re.match(r"^([1-6])\b", rowtxt)
            course = cm.group(1) if cm else str(i + 1)
            e = exh.setdefault(waku, {"tenji": "", "tilt": "", "course": "", "st": ""})
            e["course"] = course
            e["st"] = st
    return {"weather": weather, "exh": exh}

def _expand_grid(table):
    """rowspan/colspan を展開したセルテキストのグリッドを返す"""
    grid = []
    carry = {}  # col -> (text, remaining rows)
    for tr in table.find_all("tr"):
        row = []
        col = 0
        cells = tr.find_all(["td", "th"])
        ci = 0
        while ci < len(cells) or col in carry:
            if col in carry:
                txt, rem = carry[col]
                row.append(txt)
                if rem <= 1:
                    del carry[col]
                else:
                    carry[col] = (txt, rem - 1)
                col += 1
                continue
            if ci >= len(cells):
                break
            c = cells[ci]; ci += 1
            txt = clean(c.get_text())
            rs = int(c.get("rowspan") or 1)
            cs = int(c.get("colspan") or 1)
            for k in range(cs):
                row.append(txt)
                if rs > 1:
                    carry[col] = (txt, rs - 1)
                col += 1
        grid.append(row)
    return grid

def _odds_from_grid(grid, cols_per_block, sort_combo):
    out = {}
    if not grid:
        return out
    nblocks = 6
    for r in range(1, len(grid)):
        row = grid[r]
        for b in range(nblocks):
            base = b * cols_per_block
            if base + cols_per_block - 1 >= len(row):
                continue
            labels = row[base:base + cols_per_block - 1]
            val = row[base + cols_per_block - 1]
            if not val or not re.match(r"^[\d.]+$", val):
                continue
            if any(not re.match(r"^\d+$", x or "") for x in labels):
                continue
            nums = [b + 1] + [int(x) for x in labels]
            if len(set(nums)) != len(nums):
                continue
            combo = sorted(nums) if sort_combo else nums
            out["-".join(str(x) for x in combo)] = float(val)
    return out

def parse_odds(html, kind):
    """kind: '3t' | '3f' | '2tf' -> {'t3': {...}} 等"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    tables = [t for t in soup.find_all("table") if len(t.find_all("tr")) >= 3]
    if kind == "3t":
        return {"t3": _odds_from_grid(_expand_grid(tables[0]), 3, False)} if tables else {"t3": {}}
    if kind == "3f":
        return {"t3f": _odds_from_grid(_expand_grid(tables[0]), 3, True)} if tables else {"t3f": {}}
    if kind == "2tf":
        res = {"t2": {}, "t2f": {}}
        if len(tables) >= 1:
            res["t2"] = _odds_from_grid(_expand_grid(tables[0]), 2, False)
        if len(tables) >= 2:
            res["t2f"] = _odds_from_grid(_expand_grid(tables[1]), 2, True)
        return res
    return {}

# ---------------- md builder ----------------

def fmt_st(st):
    if st in ("", None, "―"):
        return "―"
    return st

def race_to_md(venue_name, rno, title, racelist, before, odds, odds_at):
    lines = []
    dl = racelist["deadlines"][rno - 1] if len(racelist["deadlines"]) >= rno else ""
    lines.append(f"場: {venue_name} | {rno}R {racelist['raceName']} | 締切 {dl} | {racelist['distance']} | {title}")
    if before and before.get("weather"):
        lines.append(f"気象: {before['weather']}")
    exh = (before or {}).get("exh", {})
    for r in racelist["racers"]:
        sess = ",".join(r["session"]) if r["session"] else "―"
        lines.append(
            f"{r['waku']}枠: {r['name']} ({r['regNo']}/{r['class']}/{r['branch']}/{r['age']}歳/{r['weightKg']}kg) "
            f"F{r['f']} L{r['l']} ST{r['st']} | 全国 {r['zenkoku'][0]}/{r['zenkoku'][1]} | 当地 {r['touchi'][0]}/{r['touchi'][1]} | "
            f"M{r['motor'][0]} {r['motor'][1]} | B{r['boat'][0]} {r['boat'][1]} | 今節: {sess}")
        e = exh.get(r["waku"])
        if e and (e["tenji"] or e["tilt"] or e["course"] or e["st"]):
            lines.append(
                f"展示: 展示タイム {e['tenji'] or '―'} / 周回 ― / 周り足 ― / 直線 ― / "
                f"展示ST {fmt_st(e['st'])} / チルト {e['tilt'] or '―'} / 進入 {e['course'] or '―'}")
    if odds:
        lines.append(f"オッズ取得: {odds_at}")
        names = {"t3": "オッズ3連単", "t3f": "オッズ3連複", "t2": "オッズ2連単", "t2f": "オッズ2連複"}
        for k in ("t3", "t3f", "t2", "t2f"):
            if odds.get(k):
                items = sorted(odds[k].items(), key=lambda kv: [int(x) for x in kv[0].split("-")])
                lines.append(f"{names[k]}: " + ", ".join(f"{c}={v}" for c, v in items))
    return "\n".join(lines)

# ---------------- HTTP ----------------

class Fetcher:
    def __init__(self):
        self.opener = urllib.request.build_opener()
        self.opener.addheaders = [("User-Agent", UA), ("Accept-Language", "ja")]
    def get(self, url, retries=1):
        for i in range(retries + 1):
            try:
                with self.opener.open(url, timeout=25) as r:
                    return r.read().decode("utf-8", errors="ignore")
            except Exception:
                if i == retries:
                    return None
                time.sleep(2)
        return None

def fetch_race(fetcher, jcd, rno, hd, level=2):
    # level: 2=出走表+直前+オッズ / 1=出走表+直前 / 0=出走表のみ
    rl = fetcher.get(f"{BASE}/racelist?rno={rno}&jcd={jcd}&hd={hd}")
    if not rl:
        return None
    racelist = parse_racelist(rl)
    if len(racelist["racers"]) < 6:
        return None
    before, odds = None, {}
    if level >= 1:
        bi = fetcher.get(f"{BASE}/beforeinfo?rno={rno}&jcd={jcd}&hd={hd}")
        if bi:
            before = parse_beforeinfo(bi)
    if level >= 2:
        for kind, page in (("3t", "odds3t"), ("3f", "odds3f"), ("2tf", "odds2tf")):
            oh = fetcher.get(f"{BASE}/{page}?rno={rno}&jcd={jcd}&hd={hd}")
            if oh:
                odds.update(parse_odds(oh, kind))
    return {"racelist": racelist, "before": before, "odds": odds}

# ---------------- modes ----------------

def mode_samples(d):
    rl = parse_racelist(open(os.path.join(d, "racelist02_8.html"), encoding="utf-8").read())
    bi = parse_beforeinfo(open(os.path.join(d, "beforeinfo02_8.html"), encoding="utf-8").read())
    odds = {}
    odds.update(parse_odds(open(os.path.join(d, "odds3t02_8.html"), encoding="utf-8").read(), "3t"))
    odds.update(parse_odds(open(os.path.join(d, "odds3f02_8.html"), encoding="utf-8").read(), "3f"))
    odds.update(parse_odds(open(os.path.join(d, "odds2tf02_8.html"), encoding="utf-8").read(), "2tf"))
    print(race_to_md("戸田", 8, "ステラアートカップ（3日目）", rl, bi, odds, "13:56"))
    print("# odds counts:", {k: len(v) for k, v in odds.items()}, file=sys.stderr)

def mode_cycle(repo):
    now = datetime.now(JST)
    hd = now.strftime("%Y%m%d")
    subprocess.run(["git", "-C", repo, "pull", "--rebase", "-q"], capture_output=True)
    data_path = os.path.join(repo, "data.json")
    data = json.load(open(data_path, encoding="utf-8")) if os.path.exists(data_path) else {"races": []}
    known = {(r["venue"], r["raceNo"]): r for r in data.get("races", [])}
    fetcher = Fetcher()
    idx_html = fetcher.get(f"{BASE}/index?hd={hd}")
    if not idx_html:
        print("index fetch failed", file=sys.stderr)
        return 1
    venues = parse_index(idx_html)
    print(f"venues={len(venues)}", file=sys.stderr)
    md_blocks = []
    odds_at = now.strftime("%H:%M")
    # Phase A: raceindex（締切一覧）を必要な場だけ並行取得する
    # 既知の未来レースが無くカバーに穴がある場と、次のレースが近い場だけ
    need_ri = []
    for jcd, v in venues.items():
        future_known = [r for (vn, _), r in known.items()
                        if vn == v["name"] and datetime.fromisoformat(r["deadline"]) > now]
        if future_known:
            earliest = min(datetime.fromisoformat(r["deadline"]) for r in future_known)
            if (earliest - now).total_seconds() > 50 * 60:
                continue  # 余裕がある場はこのサイクルでは触らない
        need_ri.append((jcd, v))

    def _get_ri(jv):
        jcd, v = jv
        f = Fetcher()
        ri = f.get(f"{BASE}/raceindex?jcd={jcd}&hd={hd}")
        if not ri:
            return jcd, v, None
        return jcd, v, parse_raceindex_deadlines(ri)

    from concurrent.futures import ThreadPoolExecutor
    ri_results = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for jcd, v, deadlines in ex.map(_get_ri, need_ri):
            if deadlines:
                ri_results.append((jcd, v, deadlines))
            else:
                print(f"raceindex empty/failed {v['name']}", file=sys.stderr)
    # Phase B: 対象レースを決める（締切30分以内=フル、45分以内=直前まで、それより先は未掲載の次レース1件だけ出走表）
    tasks = []
    for jcd, v, deadlines in ri_results:
        venue_targets = []
        for rno, dl in enumerate(deadlines, start=1):
            hh, mm = dl.split(":")
            dl_dt = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
            mins = (dl_dt - now).total_seconds() / 60
            if mins <= 0:
                continue
            key = (v["name"], rno)
            if mins <= 30:
                venue_targets.append((rno, 2))
            elif mins <= 45:
                venue_targets.append((rno, 1))
            elif key not in known:
                venue_targets.append((rno, 0))  # カバー用: 出走表のみ
                break  # 次レース1つで十分（それ以降は次サイクル以降）
        for rno, level in venue_targets[:3]:
            tasks.append((jcd, v, rno, level))

    def _get_race(t):
        jcd, v, rno, level = t
        f = Fetcher()
        try:
            got = fetch_race(f, jcd, rno, hd, level=level)
        except Exception as e:
            print(f"fetch error {v['name']} {rno}R: {e}", file=sys.stderr)
            return None
        if not got:
            print(f"fetch failed {v['name']} {rno}R", file=sys.stderr)
            return None
        return race_to_md(v["name"], rno, v["title"], got["racelist"], got["before"], got["odds"], odds_at)

    with ThreadPoolExecutor(max_workers=8) as ex:
        for block in ex.map(_get_race, tasks):
            if block:
                md_blocks.append(block)
    print(f"targets={len(tasks)} blocks={len(md_blocks)}", file=sys.stderr)
    if not md_blocks:
        print("no updates", file=sys.stderr)
        return 0
    fetched_at = datetime.now(JST).isoformat(timespec="seconds")
    md_path = f"/tmp/boatrace-cycle-{now.strftime('%H%M%S')}.md"
    with open(md_path, "w", encoding="utf-8") as fp:
        fp.write("\n\n".join(md_blocks) + "\n")
    before_hash = subprocess.run(["git", "-C", repo, "hash-object", "data.json"], capture_output=True, text=True).stdout.strip()
    r = subprocess.run([sys.executable, os.path.join(repo, "tools/parse_data.py"), md_path, data_path, fetched_at],
                       capture_output=True, text=True)
    print(r.stdout.strip(), r.stderr.strip(), file=sys.stderr)
    after_hash = subprocess.run(["git", "-C", repo, "hash-object", "data.json"], capture_output=True, text=True).stdout.strip()
    if before_hash == after_hash:
        print("data.json unchanged", file=sys.stderr)
        return 0
    subprocess.run(["git", "-C", repo, "add", "data.json"], check=True)
    subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "data update (official fetcher)"], check=True)
    p = subprocess.run(["git", "-C", repo, "push", "-q"], capture_output=True, text=True)
    if p.returncode != 0:
        # 競合したら最新を取り直して同じmdで作り直し、1回だけ再送する
        subprocess.run(["git", "-C", repo, "fetch", "origin", "-q"], capture_output=True)
        subprocess.run(["git", "-C", repo, "reset", "--hard", "-q", "origin/main"], capture_output=True)
        r = subprocess.run([sys.executable, os.path.join(repo, "tools/parse_data.py"), md_path, data_path, fetched_at],
                           capture_output=True, text=True)
        subprocess.run(["git", "-C", repo, "add", "data.json"], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "data update (official fetcher)"], capture_output=True)
        p = subprocess.run(["git", "-C", repo, "push", "-q"], capture_output=True, text=True)
    print("pushed" if p.returncode == 0 else f"push failed: {p.stderr[:200]}", file=sys.stderr)
    return 0 if p.returncode == 0 else 1

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    s1 = sub.add_parser("samples"); s1.add_argument("dir")
    s2 = sub.add_parser("cycle"); s2.add_argument("--repo", required=True)
    args = ap.parse_args()
    if args.mode == "samples":
        mode_samples(args.dir)
    elif args.mode == "cycle":
        sys.exit(mode_cycle(args.repo))

if __name__ == "__main__":
    main()
