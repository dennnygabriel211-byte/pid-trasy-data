import json
import re
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

BASE_URL = "https://mobilnitabla.cz"

IGNORED_NOTES = {
    "", "-", "—", "bez reklamy", "nema", "nemá", "standard", "standardní",
    "základní", "pid", "klasický", "klasický nátěr", "bez polepu", "neznámý"
}


def infer_tram_type(reg_str):
    try:
        r = int(reg_str)
    except ValueError:
        return "Tramvaj"
    if 9501 <= r <= 9700:
        return "Škoda 52T"
    if 9201 <= r <= 9450:
        return "Škoda 15T"
    if 9111 <= r <= 9170:
        return "Škoda 14T"
    if 9001 <= r <= 9111:
        return "Tatra KT8D5"
    if 8000 <= r <= 8750:
        return "Tatra T3"
    if 5400 <= r <= 5599:
        return "Pracovní / Mazačka"
    if r < 8000:
        return "Historická tramvaj"
    return "Tramvaj"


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


def is_valid_ad_note(note):
    clean = re.sub(r"\s+", " ", str(note)).strip()
    if len(clean) < 2:
        return False
    if clean.lower() in IGNORED_NOTES:
        return False
    if re.fullmatch(r"\d{1,4}(:\d{2})?", clean):
        return False
    return True


def add_record(records, reg, typ, popis):
    reg = str(reg).strip()
    if not re.fullmatch(r"\d{3,5}", reg):
        return
    popis = re.sub(r"\s+", " ", str(popis)).strip()
    if not is_valid_ad_note(popis):
        return
    typ = (typ or "").strip() or infer_tram_type(reg)

    if reg in records and len(records[reg]["popis"]) >= len(popis):
        return

    bg, stripe = guess_colors(popis)
    entry = {
        "ev_cislo": reg,
        "typ": typ,
        "popis": popis[:220],
    }
    if bg:
        entry["barva"] = bg
    if stripe:
        entry["pruh"] = stripe
    records[reg] = entry


def walk_json_for_ads(data, records):
    if isinstance(data, list):
        for item in data:
            walk_json_for_ads(item, records)
    elif isinstance(data, dict):
        keys_lower = {str(k).lower(): k for k in data.keys()}
        reg_val = None
        for rk in ["ev", "evc", "ev_cislo", "evidencni_cislo", "reg", "registration", "vuz", "vozidlo", "cislo", "id"]:
            if rk in keys_lower:
                val = str(data[keys_lower[rk]]).strip()
                if re.fullmatch(r"\d{3,5}", val):
                    reg_val = val
                    break

        note_val = None
        for nk in ["reklama", "polep", "poznamka", "pozn", "note", "notes", "ad", "nater", "popis", "desc", "info", "cvr", "komentar"]:
            if nk in keys_lower:
                raw_n = data[keys_lower[nk]]
                if isinstance(raw_n, str) and is_valid_ad_note(raw_n):
                    note_val = raw_n
                    break

        typ_val = ""
        for tk in ["typ", "type", "model", "vuz_typ"]:
            if tk in keys_lower and isinstance(data[keys_lower[tk]], str):
                typ_val = data[keys_lower[tk]]
                break

        if reg_val and note_val:
            add_record(records, reg_val, typ_val, note_val)

        for v in data.values():
            if isinstance(v, (dict, list)):
                walk_json_for_ads(v, records)


def parse_rendered_html(html, records):
    soup = BeautifulSoup(html, "html.parser")

    # 1. Klasické HTML tabulky (pokud mají sloupce s poznámkou/polepem/reklamou)
    for table in soup.select("table"):
        headers = [th.get_text(" ", strip=True).lower() for th in table.select("thead th, tr:first-child th")]
        ad_col = -1
        typ_col = -1
        reg_col = -1
        for idx, h in enumerate(headers):
            if any(k in h for k in ["reklam", "polep", "pozn", "nátěr", "nater", "info"]):
                ad_col = idx
            elif any(k in h for k in ["typ", "model"]):
                typ_col = idx
            elif any(k in h for k in ["ev", "číslo", "cislo", "vůz", "vuz"]):
                reg_col = idx

        for tr in table.select("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cells) < 2:
                continue

            reg = None
            found_reg_idx = -1
            if 0 <= reg_col < len(cells):
                m = re.search(r"\b(\d{4})\b", cells[reg_col])
                if m:
                    reg = m.group(1)
                    found_reg_idx = reg_col
            if not reg:
                for i, c in enumerate(cells[:3]):
                    m = re.search(r"\b(\d{4})\b", c)
                    if m:
                        reg = m.group(1)
                        found_reg_idx = i
                        break
            if not reg:
                continue

            typ = cells[typ_col] if 0 <= typ_col < len(cells) else ""
            if 0 <= ad_col < len(cells):
                add_record(records, reg, typ, cells[ad_col])
            else:
                # Pokud hlavička nemá jasný sloupec, vezmeme poznámky mimo linku/typ
                extra = [
                    c for i, c in enumerate(cells)
                    if i != found_reg_idx and i != typ_col and c and c != "-"
                ]
                if extra:
                    add_record(records, reg, typ, " • ".join(extra))


def main():
    records = {}
    captured_json_urls = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="cs-CZ",
        )
        page = context.new_page()

        def handle_response(response):
            try:
                ct = (response.headers.get("content-type") or "").lower()
                url = response.url
                if "json" in ct or url.endswith(".json") or "/api/" in url or "firebase" in url or "supabase" in url:
                    captured_json_urls.append(url)
                    data = response.json()
                    walk_json_for_ads(data, records)
            except Exception:
                pass

        page.on("response", handle_response)

        print(f"Otevírám v prohlížeči: {BASE_URL} ...")
        page.goto(BASE_URL, wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(3000)

        html_main = page.content()
        parse_rendered_html(html_main, records)

        # Zjistíme všechny odkazy v navigaci / na stránce
        soup = BeautifulSoup(html_main, "html.parser")
        links = []
        seen = {BASE_URL, BASE_URL + "/"}
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith("/"):
                full = BASE_URL + href
            elif href.startswith(BASE_URL):
                full = href
            else:
                continue
            if full not in seen:
                seen.add(full)
                links.append((a.get_text(" ", strip=True), full))

        print(f"Nalezené odkazy na webu ({len(links)}): {[t + ' -> ' + u for t, u in links[:12]]}")

        # Projdeme stránky, které vypadají jako vozy / reklamy / vypravenost
        for label, url in links:
            if any(k in (label + " " + url).lower() for k in ["voz", "reklam", "polep", "tram", "seznam", "vyprav"]):
                try:
                    print(f"Otevírám podstránku: {url}")
                    page.goto(url, wait_until="networkidle", timeout=30000)
                    page.wait_for_timeout(2500)
                    parse_rendered_html(page.content(), records)
                except Exception as e:
                    print(f"  -> chyba podstránky: {e}")

        browser.close()

    print(f"Zachycených datových JSON/API přenosů: {len(captured_json_urls)}")
    for u in captured_json_urls[:10]:
        print(f"  -> JSON zdroj: {u}")

    if not records:
        print("Upozornění: Ani po spuštění JavaScriptu nebyly nalezeny žádné záznamy polepů.")
        return

    sorted_list = [records[k] for k in sorted(records.keys(), key=lambda x: int(x))]
    with open("polepy_seznam.json", "w", encoding="utf-8") as f:
        json.dump(sorted_list, f, ensure_ascii=False, indent=2)

    by_reg = {
        item["ev_cislo"]: {k: v for k, v in item.items() if k != "ev_cislo"}
        for item in sorted_list
    }
    with open("polepy.json", "w", encoding="utf-8") as f:
        json.dump(by_reg, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    print(f"Hotovo! Uloženo {len(sorted_list)} vozů do polepy_seznam.json a polepy.json.")


if __name__ == "__main__":
    main()
