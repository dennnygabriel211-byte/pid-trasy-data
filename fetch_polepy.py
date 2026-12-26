import json
import re
import time
import urllib.parse
import urllib.request
from bs4 import BeautifulSoup

BASE_URL = "https://seznam-autobusu.cz"
START_URL = "https://seznam-autobusu.cz/dopravce/dopravni-podnik-hl-m-prahy"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Accept-Language": "cs-CZ,cs;q=0.9",
}


def fetch_html(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", errors="replace")


def guess_colors(text):
    t = text.lower()
    if "vánočn" in t or "vanocn" in t:
        return "#B91C1C", "#FACC15"
    if "retro" in t or "krém" in t:
        return "#FEF3C7", "#B91C1C"
    if "žlut" in t:
        return "#FACC15", "#B91C1C"
    if "modr" in t:
        return "#1D4ED8", "#F8FAFC"
    if "zelen" in t:
        return "#15803D", "#F8FAFC"
    if "oranž" in t:
        return "#EA580C", "#F8FAFC"
    if "fialov" in t:
        return "#6D28D9", "#F8FAFC"
    if "růžov" in t:
        return "#DB2777", "#F8FAFC"
    if "čern" in t or "vínov" in t:
        return "#1E293B", "#7F1D1D"
    if "stříbr" in t or "šed" in t:
        return "#CBD5E1", "#B91C1C"
    if "červen" in t:
        return "#B91C1C", "#F8FAFC"
    if "bíl" in t:
        return "#F8FAFC", "#DC2626"
    return None, None


def parse_table_rows(soup, results):
    for tr in soup.select("table tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(cells) < 3:
            continue

        row_text = " | ".join(cells)
        # Hledáme sloupec s evidenčním číslem (3–5 číslic)
        reg = None
        reg_idx = -1
        for idx, c in enumerate(cells[:4]):
            m = re.fullmatch(r"\d{3,5}", c.strip())
            if m:
                reg = m.group(0)
                reg_idx = idx
                break
        if not reg:
            continue

        # Poslední sloupce většinou obsahují nátěr / reklamu / poznámku
        tail_parts = [c for i, c in enumerate(cells) if i > reg_idx and c and c != "-"]
        if not tail_parts:
            continue

        desc = " • ".join(tail_parts)
        if len(desc) < 2:
            continue

        bg, stripe = guess_colors(desc)
        entry = {"popis": desc[:180]}
        if bg:
            entry["barva"] = bg
        if stripe:
            entry["pruh"] = stripe
        results[reg] = entry


def main():
    print(f"Připojuji se na {START_URL} ...")
    try:
        start_html = fetch_html(START_URL)
    except Exception as e:
        print(f"Web nepustil stažení ({e}). Zůstávám beze změny.")
        return

    soup = BeautifulSoup(start_html, "html.parser")
    results = {}
    parse_table_rows(soup, results)

    # Najdeme odkazy na seznamy vozů nebo provozovny DPP
    candidate_urls = []
    seen_urls = {START_URL}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = urllib.parse.urljoin(BASE_URL, href)
        if not full.startswith(BASE_URL):
            continue
        if any(k in href for k in ["/seznam", "/provozovna/", "operatorId=", "dopravce/dopravni-podnik-hl-m-prahy"]):
            if full not in seen_urls and "aktuality" not in href and "fotky" not in href:
                seen_urls.add(full)
                candidate_urls.append(full)

    print(f"Nalezeno odkazů na podstránky seznamů: {len(candidate_urls)}")

    # Projdeme omezený počet stránek slušně s pauzou, aby nás server nezablokoval
    max_pages = 35
    visited = 0
    queue = candidate_urls[:]

    while queue and visited < max_pages:
        url = queue.pop(0)
        visited += 1
        print(f"[{visited}/{max_pages}] Stahuji: {url}")
        try:
            time.sleep(0.8)
            html = fetch_html(url)
            sub_soup = BeautifulSoup(html, "html.parser")
            before = len(results)
            parse_table_rows(sub_soup, results)
            print(f"  -> vozů celkem v přehledu: {len(results)} (+{len(results) - before})")

            # Případné další stránkování (?page=...)
            for a in sub_soup.find_all("a", href=True):
                href = a["href"]
                if "page=" in href or "strana=" in href:
                    nxt = urllib.parse.urljoin(BASE_URL, href)
                    if nxt not in seen_urls and len(queue) < 40:
                        seen_urls.add(nxt)
                        queue.append(nxt)
        except Exception as e:
            print(f"  -> přeskočeno ({e})")

    if results:
        with open("polepy.json", "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, separators=(",", ":"))
        print(f"Hotovo! Uloženo {len(results)} vozů do polepy.json.")
    else:
        print("Nepodařilo se vytěžit žádné záznamy z tabulek (stránka má možná jinou strukturu nebo ochranu).")


if __name__ == "__main__":
    main()
