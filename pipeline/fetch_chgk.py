"""Скачивает вопросы ТВ «Что? Где? Когда?» с архива чгк-инфо.рф в web/chgk/ГОД.json.

Запуск: python3 pipeline/fetch_chgk.py [год_с] [год_по]   (по умолчанию 2005 2026)
Страницы кэшируются в data/raw/chgk/, повторный запуск в сеть не ходит.
"""
import collections, html, json, pathlib, random, re, sys, time, urllib.parse, urllib.request

BASE = "https://xn----etbqgrg5bs.xn--p1ai"
ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "data/raw/chgk"
UA = "Mozilla/5.0 (compatible; brainboy-quiz-trainer/1.0; +https://brainboy-abu.vercel.app)"


def get(url):
    """HTML страницы: из кэша или из сети (один поток, пауза 1 с)."""
    url = urllib.parse.urljoin(BASE + "/", url)
    f = CACHE / (re.sub(r"[^\w.-]+", "_", url.split("://", 1)[1].split("/", 1)[-1]) or "index")
    if not f.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(urllib.parse.quote(url, safe=":/?=&%"), headers={"User-Agent": UA})
        for attempt in range(3):
            try:
                f.write_bytes(urllib.request.urlopen(req, timeout=60).read())
                break
            except OSError as e:
                print("retry", url, e, file=sys.stderr)
                time.sleep(5)
        time.sleep(1)
    return f.read_text("utf-8", "replace")


def text(h):
    h = re.sub(r"<(video|script|style)\b.*?</\1>", "", h, flags=re.S)
    h = re.sub(r"</p>|<br\s*/?>|</li>|</div>", "\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", "", h)).replace("\xa0", " ")
    return "\n".join(l for l in (" ".join(x.split()) for x in t.split("\n")) if l)


def parse_game(url, page, year, stats):
    """Вопросы одной игры. Раунд = <div id="rauN">, блиц = несколько <div class="row bliz">."""
    date = re.search(r"/(\d\d)(\d\d)(\d{4})", url)
    gid = "".join(date.group(3, 2, 1)) if date else url.rsplit("/", 1)[-1]
    game = text(re.search(r"<h1>(.*?)</h1>", page, re.S).group(1))
    # id раунда бывает и rau7_0 (сбой нумерации), и rau2_5 (игра из нескольких мини-игр)
    rounds = re.split(r'<div(?: class="row vopit")? id="rau([\d_]+)">', page.split('id="resigr"')[0])
    for j, (rn, rnd) in enumerate(zip(rounds[1::2], rounds[2::2])):
        rid = rn + "x" * rounds[1 : 2 * j + 1 : 2].count(rn)  # на сайте встречаются повторы id
        h3 = text(re.search(r"<h3>(.*?)</h3>", rnd, re.S).group(1))
        units = re.split(r'<div class="row bliz"', rnd)
        blitz = len(units) > 1
        right = re.search(r"<strong>[^<]*равильны[йе] ответы?:?\s*</strong>:?(.*?)</?p>", rnd, re.S)
        right = text(right.group(1)) if right else ""
        if not right and rn + "_0" in rounds:  # раунд аннулирован и переигран в rauN_0
            stats["раунд аннулирован"] += 1
            continue
        parts = [a.strip() for a in right.split(". ")] if blitz else [right]
        for k, unit in enumerate(units[1:] if blitz else units, 1):
            m = re.search(r"<strong>\s*ВОПРОС([^<]*)</strong>(.*?)<strong>[^<]*ОТВЕТ[^<]*</strong>(.*)", unit, re.S)
            if not m:
                stats["без разметки ВОПРОС/ОТВЕТ"] += 1
                continue
            head = unit[: m.start(2)]
            media = unit[head.find("col-md-3") if "col-md-3" in head else m.start(2) : m.start(3)]
            if re.search(r"<(video|iframe)", media):
                stats["видеовопрос"] += 1
                continue
            question = text(m.group(2))
            ps = text(m.group(3)).split("\n")
            i = next((i for i, p in enumerate(ps) if p.startswith("Правильный ответ:")), None)
            own = "" if i is None else ps[i].split(":", 1)[1].strip()  # слова ведущего после «Правильный ответ:»
            comment = own or ("" if i is None else " ".join(ps[i + 1 : i + 2]))
            answer = (parts[k - 1] if len(parts) == len(units) - blitz else "").rstrip(".")
            if not right:  # нет краткой сводки — берём слова ведущего
                answer, comment = own, ""
            if not question or not answer:
                stats["без текста вопроса или ответа"] += 1
                continue
            images = [urllib.parse.urljoin(BASE, s.strip()) for s in re.findall(r'<img[^>]*src="([^"]+)"', media)]
            author = re.search(r"\((.*)\)\s*$", text(m.group(1)) if blitz and "(" in m.group(1) else h3)
            q = {
                "id": f"{gid}-{rid}" + (f".{k}" if blitz else ""),
                "year": year,
                "game": game,
                "n": rn.removesuffix("_0").replace("_", ".") + (f".{k}" if blitz else ""),
                "type": "blackbox" if re.search(r"ч[её]рн\w+ ящик", question, re.I)
                else "photo" if images else "blitz" if blitz else "text",
                "question": question,
                "answer": answer,
            }
            if comment:
                q["comment"] = comment
            if author:
                q["author"] = author.group(1)
            if images:
                q["images"] = images
            q["src"] = urllib.parse.urljoin(BASE, url) + f"#rau{rn}"
            yield q


def main(y1=2005, y2=2026):
    games = []
    for year in range(int(y1), int(y2) + 1):  # сначала всё скачиваем, потом разбираем
        season = get(f"/igry-{year // 10 * 10}-yh/sezon-{year}")
        for url in dict.fromkeys(re.findall(rf'href="([^"#]*sezon-{year}/[^"#]+)"', season)):
            games.append((year, url, get(url)))
    stats, qs = collections.Counter(), []
    for year, url, page in games:
        qs += parse_game(url, page, year, stats)
    out = ROOT / "web/chgk"  # ГОД.json + index.json {год: число вопросов}; страница грузит только выбранные годы
    out.mkdir(exist_ok=True)
    idx = out / "index.json"
    index = json.loads(idx.read_text()) if idx.exists() else {}
    for y in sorted({q["year"] for q in qs}):
        yq = [q for q in qs if q["year"] == y]
        index[str(y)] = len(yq)
        (out / f"{y}.json").write_text(json.dumps(yq, ensure_ascii=False, separators=(",", ":")), "utf-8")
        print(y, "игр:", sum(g[0] == y for g in games), "вопросов:", len(yq))
    idx.write_text(json.dumps(dict(sorted(index.items()))))
    print("всего:", len(qs), "| типы:", dict(collections.Counter(q["type"] for q in qs)))
    print("пропущено:", dict(stats), "|", sum(f.stat().st_size for f in out.iterdir()) // 1024, "КБ")
    for q in random.sample(qs, min(4, len(qs))):
        print(f"\n[{q['id']} {q['type']}] {q['question']}\n  -> {q['answer']}\n  // {q.get('comment', '')[:200]}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
