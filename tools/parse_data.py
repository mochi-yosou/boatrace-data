#!/usr/bin/env python3
"""ボートフロンティア取得データ(md)を data.json に変換する。
使い方: parse_data.py 入力md 出力json 取得時刻ISO(例 2026-12-03T15:56:00+09:00)
締切を過ぎたレースは除外する。"""
import json, re, sys
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))

def main():
    src, out, fetched_at = sys.argv[1], sys.argv[2], sys.argv[3]
    fetched_dt = datetime.fromisoformat(fetched_at)
    race_date = fetched_dt.strftime("%Y-%m-%d")
    now = datetime.now(JST)
    text = open(src, encoding="utf-8").read()

    race_re = re.compile(r"^場: (.+?) \| (\d+)R (.+?) \| 締切 (\d{1,2}):(\d{2}) \| (\S+) \| (.+)$", re.M)
    racer_re = re.compile(
        r"^(\d)枠: (.+?) \((\d+)/([AB]\d)/(.+?)/(\d+)歳/(\d+)kg\) F(\d) L(\d) ST([\d.]+|—) \| "
        r"全国 ([\d.]+)/([\d.]+) \| 当地 ([\d.]+)/([\d.]+) \| M(\d+) ([\d.]+) \| B(\d+) ([\d.]+) \| 今節: (.+)$", re.M)

    races = []
    matches = list(race_re.finditer(text))
    for i, m in enumerate(matches):
        venue, rno, rname, hh, mm, dist, title = m.groups()
        deadline = datetime.fromisoformat(f"{race_date}T{int(hh):02d}:{mm}:00+09:00")
        if deadline <= now:
            continue
        block = text[m.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        racers = []
        for r in racer_re.finditer(block):
            (waku, name, reg, klass, branch, age, weight, f, l, st,
             zw, z2, tw, t2, mno, m2, bno, b2, session) = r.groups()
            sess = [] if session.strip() in ("—", "-") else [s.strip() for s in session.split(",")]
            racers.append({
                "waku": int(waku), "name": name, "regNo": reg, "class": klass,
                "branch": branch, "age": int(age), "weightKg": int(weight),
                "f": int(f), "l": int(l), "st": None if st == "—" else float(st),
                "zenkoku": {"win": float(zw), "ren2": float(z2)},
                "touchi": {"win": float(tw), "ren2": float(t2)},
                "motor": {"no": int(mno), "ren2": float(m2)},
                "boat": {"no": int(bno), "ren2": float(b2)},
                "session": sess, "exhibition": None,
            })
        racers.sort(key=lambda x: x["waku"])
        races.append({
            "venue": venue, "raceNo": int(rno), "raceName": rname, "title": title,
            "deadline": deadline.isoformat(), "deadlineLabel": f"{int(hh)}:{mm}",
            "distance": dist, "racers": racers,
        })
    races.sort(key=lambda x: x["deadline"])
    data = {"updatedAt": fetched_dt.isoformat(), "source": "ボートフロンティア（公式発表数値）", "races": races}
    with open(out, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=1)
    print(f"races={len(races)} racers={sum(len(r['racers']) for r in races)}")

if __name__ == "__main__":
    main()
