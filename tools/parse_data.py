#!/usr/bin/env python3
"""ボートフロンティア等の取得データ(md)を data.json に変換する。
使い方: parse_data.py 入力md 出力json 取得時刻ISO(例 2026-12-03T15:56:00+09:00)
締切を過ぎたレースは除外する。
md形式: レース見出し行「場: ○○ | NR レース名 | 締切 HH:MM | H1800m | 大会名」
        任意で「気象: 」行、選手行「N枠: ...」、任意で選手行の直後に「展示: 」行。
注意: 選手行の「今節: 」は出走表テキスト表の4行目＝「成績」行の着順（SCORING.mdの
「今節成績の平均着順」）。2行目＝「進入コース」行の数字を使ってはならない
（2026-12-05に常滑4R・唐津8R・福岡3Rで進入ベースの誤読が発生し是正）。"""
import json, re, sys
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))

RACE_RE = re.compile(r"^場: (.+?) \| (\d+)R (.+?) \| 締切 (\d{1,2}):(\d{2}) \| (\S+) \| (.+)$")
RACER_RE = re.compile(
    r"^(\d)枠: (.+?) \((\d+)/([AB]\d)/(.+?)/(\d+)歳/(\d+)kg\) F(\d) L(\d) ST([\d.]+|[―—]) \| "
    r"全国 ([\d.]+)/([\d.]+) \| 当地 ([\d.]+)/([\d.]+) \| M(\d+) ([\d.]+) \| B(\d+) ([\d.]+) \| 今節: (.+)$")
EXH_RE = re.compile(
    r"^展示: 展示タイム ([\d.]+|―) / 周回 ([\d.]+|―) / 周り足 ([\d.]+|―) / 直線 ([\d.]+|―) / "
    r"展示ST (F?[\d.]+|―) / チルト (-?[\d.]+|―) / 進入 (\d+|―)$")

def num(s):
    return None if s in ("―", "—") else float(s)

def dedupe_racers(racers):
    """枠番号の重複除去（2026-12-05 下関3Rで12名化が再発した対策）。
    同一枠が2行以上あった場合、先頭行（＝正しい出走表の行）を残す。
    安定ソート済みを前提とするため、元データで正しい6名が先に並んでいれば
    正しい方が残る。枠は1〜6のみ有効。"""
    seen = set()
    out = []
    for x in racers:
        if x.get("waku") not in (1, 2, 3, 4, 5, 6) or x["waku"] in seen:
            continue
        seen.add(x["waku"])
        out.append(x)
    return out

def main():
    src, out, fetched_at = sys.argv[1], sys.argv[2], sys.argv[3]
    fetched_dt = datetime.fromisoformat(fetched_at)
    race_date = fetched_dt.strftime("%Y-%m-%d")
    now = datetime.now(JST)
    races = []
    cur = None
    for line in open(src, encoding="utf-8"):
        line = line.strip()
        m = RACE_RE.match(line)
        if m:
            venue, rno, rname, hh, mm, dist, title = m.groups()
            deadline = datetime.fromisoformat(f"{race_date}T{int(hh):02d}:{mm}:00+09:00")
            cur = {"venue": venue, "raceNo": int(rno), "raceName": rname, "title": title,
                   "deadline": deadline.isoformat(), "deadlineLabel": f"{int(hh)}:{mm}",
                   "distance": dist, "weather": None, "racers": [], "_deadline": deadline}
            races.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("気象:"):
            cur["weather"] = line[len("気象:"):].strip()
            continue
        if line.startswith("オッズ取得:"):
            cur.setdefault("odds", {})["at"] = line[len("オッズ取得:"):].strip()
            continue
        if line.startswith("オッズ3連単:") or line.startswith("オッズ2連単:") or line.startswith("オッズ3連複:") or line.startswith("オッズ2連複:"):
            key = {"オッズ3連単": "t3", "オッズ2連単": "t2", "オッズ3連複": "t3f", "オッズ2連複": "t2f"}[line.split(":", 1)[0].split("：", 1)[0]]
            body = line.split(":", 1)[1] if ":" in line else line.split("：", 1)[1]
            odds = {}
            for part in body.split(","):
                part = part.strip()
                if not part or "=" not in part:
                    continue
                combo, val = part.split("=", 1)
                try:
                    odds[combo.strip()] = float(val.strip())
                except ValueError:
                    pass
            if odds:
                cur.setdefault("odds", {})[key] = odds
            continue
        m = RACER_RE.match(line)
        if m:
            (waku, name, reg, klass, branch, age, weight, f, l, st,
             zw, z2, tw, t2, mno, m2, bno, b2, session) = m.groups()
            sess = [] if session.strip() in ("―", "—", "-") else [s.strip() for s in session.split(",")]
            cur["racers"].append({
                "waku": int(waku), "name": name, "regNo": reg, "class": klass,
                "branch": branch, "age": int(age), "weightKg": int(weight),
                "f": int(f), "l": int(l), "st": None if st in ("―", "—") else float(st),
                "zenkoku": {"win": float(zw), "ren2": float(z2)},
                "touchi": {"win": float(tw), "ren2": float(t2)},
                "motor": {"no": int(mno), "ren2": float(m2)},
                "boat": {"no": int(bno), "ren2": float(b2)},
                "session": sess, "exhibition": None})
            continue
        m = EXH_RE.match(line)
        if m and cur["racers"]:
            tenji, shukai, mawari, choku, tenji_st, tilt, shinnyu = m.groups()
            cur["racers"][-1]["exhibition"] = {
                "tenjiTime": num(tenji), "shukaiTime": num(shukai),
                "mawariashiTime": num(mawari), "chokusenTime": num(choku),
                "tenjiSt": num(tenji_st.lstrip("F")), "tilt": num(tilt),
                "shinnyu": None if shinnyu == "―" else int(shinnyu)}
    races = [r for r in races if r["_deadline"] > now]
    for r in races:
        del r["_deadline"]
        r["racers"].sort(key=lambda x: x["waku"])
        r["racers"] = dedupe_racers(r["racers"])
    races.sort(key=lambda x: x["deadline"])
    # 既存 data.json とマージする：今回取得したレースは新しい内容で置き換え、
    # 取得範囲外で締切がまだ来ていないレースは既存の内容を保持する。
    # 締切を過ぎたレースは保持しない。配点（weights）とモデル版数も引き継ぐ。
    import os
    prev_races = []
    prev_meta = {}
    if os.path.exists(out):
        try:
            prev = json.load(open(out, encoding="utf-8"))
            prev_races = prev.get("races", [])
            for k in ("weights", "modelVersion"):
                if k in prev:
                    prev_meta[k] = prev[k]
        except Exception:
            pass
    prev_by_key = {(r["venue"], r["raceNo"]): r for r in prev_races}
    for r in races:
        prev_r = prev_by_key.get((r["venue"], r["raceNo"]))
        prev_odds = (prev_r or {}).get("odds") or {}
        if "odds" not in r:
            if prev_odds:
                r["odds"] = prev_odds
        else:
            # 券種別に引き継ぐ: 新mdに無い券種は前回値を残す（1券種だけ取得失敗しても他券種を失わない）
            merged = dict(prev_odds)
            merged.update(r["odds"])
            if "at" not in r["odds"] and "at" in prev_odds:
                merged["at"] = prev_odds["at"]
            r["odds"] = merged
    new_keys = {(r["venue"], r["raceNo"]) for r in races}
    for r in prev_races:
        if (r["venue"], r["raceNo"]) in new_keys:
            continue
        try:
            dl = datetime.fromisoformat(r["deadline"])
        except Exception:
            continue
        if dl > now:
            r["racers"] = dedupe_racers(r["racers"])
            races.append(r)
    races.sort(key=lambda x: x["deadline"])
    data = {"updatedAt": fetched_dt.isoformat(), "source": "ボートフロンティア／公式直前情報（公式発表数値）", "races": races}
    data.update(prev_meta)
    with open(out, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=1)
    print(f"races={len(races)} racers={sum(len(r['racers']) for r in races)}")

if __name__ == "__main__":
    main()
