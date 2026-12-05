import json
import re
import time
import urllib.parse
import urllib.request
from bs4 import BeautifulSoup

BASE_URL = "https://mobilnitabla.cz"

# Hlavičky napodobující běžný prohlížeč Chrome v češtině (ochrana proti blokování)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
    "Referer": "https://mobilnitabla.cz/",
    "Cache-Control": "no-cache",
}

IGNORED_NOTES = {
    "", "-", "—", "bez reklamy", "nema", "nemá", "standard", "standardní",
    "základní", "pid", "klasický", "klasický nátěr", "bez polepu"
}


def fetch_text(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read()
        return raw.decode("utf-8", errors="replace")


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
    clean = note.strip()
    if len(clean) < 2:
        return False
    if clean.lower() in IGNORED_NOTES:
        return False
    # Vyřadíme čistě číselné údaje (např. linku nebo pořadí)
    if re.fullmatch(r"\d{1,4}", clean):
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

    # Pokud už vůz máme, ponecháme delší/podrobnější popis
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


def parse_html_tables(html, records):
    soup = BeautifulSoup(html, "html.parser")
    for tr in soup.select("table tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(cells) < 2:
            continue
        reg = None
        reg_idx = -1
        for i, c in enumerate(cells[:3]):
            m = re.search(r"\b(\d{4})\b", c)
            if m:
                reg = m.group(1)
                reg_idx = i
                break
        if not reg:
            continue

        typ = ""
        notes = []
        for i, c in enumerate(cells):
            if i == reg_idx or not c or c == "-":
                continue
            if any(k in c.lower() for k in ["15t", "14t", "52t", "t3", "kt8", "škoda", "tatra", "sor", "solaris"]):
                if not typ:
                    typ = c
                    continue
            notes.append(c)

        if notes:
            add_record(records, reg, typ, " • ".join(notes))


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
        for nk in ["reklama", "polep", "poznamka", "pozn", "note", "notes", "ad", "nater", "popis", "desc", "info", "cvr"]:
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


def discover_extra_endpoints(html):
    soup = BeautifulSoup(html, "html.parser")
    page_urls = set()
    data_urls = set()

    for a in soup.find_all("a", href=True):
        href = a["href"]
        if any(k in href.lower() for k in ["voz", "reklam", "polep", "tram", "seznam"]):
            full = urllib.parse.urljoin(BASE_URL, href)
            if full.startswith(BASE_URL):
                page_urls.add(full)

    # Hledání vložených odkazů na JSON nebo API v HTML a JS skriptech
    for m in re.findall(r'["\']((?:https?://[^"\']+)?(?:/api/[^"\']+|/data/[^"\']+|[^"\']+\.json))["\']', html):
        full = urllib.parse.urljoin(BASE_URL, m)
        if full.startswith(BASE_URL):
            data_urls.add(full)

    script_urls = []
    for s in soup.find_all("script", src=True):
        full = urllib.parse.urljoin(BASE_URL, s["src"])
        if full.startswith(BASE_URL):
            script_urls.append(full)

    return sorted(page_urls), sorted(data_urls), script_urls[:3]


def main():
    print(f"Stahuji hlavní stránku {BASE_URL} ...")
    try:
        main_html = fetch_text(BASE_URL)
    except Exception as e:
        print(f"Nepodařilo se připojit k {BASE_URL}: {e}")
        return

    records = {}
    parse_html_tables(main_html, records)

    # Kontrola vloženého JSONu přímo v HTML (např. __NEXT_DATA__ nebo skript)
    for m in re.findall(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', main_html, re.S):
        try:
            walk_json_for_ads(json.loads(m), records)
        except Exception:
            pass

    page_urls, data_urls, script_urls = discover_extra_endpoints(main_html)

    # Prohledání hlavních JS souborů stránky, jestli neobsahují skrytý odkaz na API/JSON
    for js_url in script_urls:
        try:
            time.sleep(0.5)
            js_text = fetch_text(js_url)
            for m in re.findall(r'["\']((?:https?://[^"\']+)?(?:/api/[^"\']+|/data/[^"\']+|[^"\']+\.json))["\']', js_text):
                full = urllib.parse.urljoin(BASE_URL, m)
                if full.startswith(BASE_URL):
                    data_urls.add(full)
        except Exception:
            pass

    print(f"Nalezeno podstránek: {len(page_urls)}, nalezeno JSON/API odkazů: {len(data_urls)}")

    for url in list(data_urls)[:15]:
        try:
            time.sleep(0.6)
            print(f"Kontroluji datový zdroj: {url}")
            txt = fetch_text(url)
            walk_json_for_ads(json.loads(txt), records)
        except Exception as e:
            print(f"  -> přeskočeno ({e})")

    for url in page_urls[:15]:
        try:
            time.sleep(0.6)
            print(f"Kontroluji podstránku: {url}")
            html = fetch_text(url)
            parse_html_tables(html, records)
        except Exception as e:
            print(f"  -> přeskočeno ({e})")

    if not records:
        print("Upozornění: Zatím nebyly nalezeny žádné záznamy o polepech (stránka může data načítat až po spuštění JavaScriptu nebo používá jinou strukturu).")
        return

    sorted_list = [records[k] for k in sorted(records.keys(), key=lambda x: int(x))]
    with open("polepy_seznam.json", "w", encoding="utf-8") as f:
        json.dump(sorted_list, f, ensure_ascii=False, indent=2)

    # Slovník podle ev. č. přímo pro mapovou aplikaci (VehicleSilhouette)
    by_reg = {
        item["ev_cislo"]: {
            k: v for k, v in item.items() if k != "ev_cislo"
        }
        for item in sorted_list
    }
    with open("polepy.json", "w", encoding="utf-8") as f:
        json.dump(by_reg, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    print(f"Hotovo! Uloženo {len(sorted_list)} vozů s polepem do polepy_seznam.json a polepy.json.")


if __name__ == "__main__":
    main()
