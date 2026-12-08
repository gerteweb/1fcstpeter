"""Holt Kader, Spiele und Tabelle des 1. FC St. Peter von hflgraz.at
und schreibt sie nach data/hfl.json (Fotos nach img/hfl/).

Läuft automatisch über GitHub Actions (.github/workflows/hfl.yml),
kann aber auch von Hand gestartet werden:  python tools/hfl_scraper.py
Benötigt: pip install requests beautifulsoup4
"""
import json, os, re, sys, datetime
import requests
from bs4 import BeautifulSoup

BASE = "https://hflgraz.at/"
TEAM_ID = 121
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "hfl.json")
IMG = os.path.join(ROOT, "img", "hfl")
S = requests.Session()
S.headers["User-Agent"] = "Vereinswebsite-Abgleich (1x pro Stunde)"


def get(url):
    r = S.get(BASE + url, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.content, "html.parser")


def txt(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def logo_name(src):
    """Dateiname aus dem Bildpfad, z.B. pictures/logo/pic_Logo_111_x.png -> logo_pic_Logo_111_x"""
    return "logo_" + os.path.splitext(os.path.basename(src.split("?")[0]))[0]


def save_img(src, name):
    """Bild einmal herunterladen; vorhandene Dateien werden wiederverwendet."""
    if not src:
        return None
    os.makedirs(IMG, exist_ok=True)
    ext = os.path.splitext(src)[1].lower() or ".jpg"
    fn = name + ext
    path = os.path.join(IMG, fn)
    if not os.path.exists(path):
        try:
            r = S.get(BASE + src, timeout=30)
            r.raise_for_status()
            open(path, "wb").write(r.content)
        except Exception as e:
            print("Bild fehlt:", src, e, file=sys.stderr)
            return None
    return "img/hfl/" + fn


def num(s):
    s = (s or "").strip()
    return int(s) if s.lstrip("-").isdigit() else None


def spiele(page):
    out = []
    for sl in page.select(".hfl-swiper-slide"):
        full = txt(sl)
        m = re.search(r"(\d{2}\.\d{2}\.\d{4})\s+(\d{1,2}:\d{2})", full)
        sc = [x.get_text(strip=True) for x in sl.select(".resultDisplayDiv")]
        names = [x.get_text(strip=True) for x in sl.select(".outfit12pxBold")]
        names = [n for n in names if n and n != "\xa0"]
        info = [txt(x) for x in sl.select(".outfit14px")]
        logos = [i.get("src") for i in sl.select("img") if "logo" in (i.get("src") or "")]
        out.append({
            "datum": m.group(1) if m else None,
            "zeit": m.group(2) if m else None,
            "heim": names[0] if names else "",
            "gast": names[-1] if names else "",
            "th": num(sc[0]) if len(sc) > 0 else None,
            "tg": num(sc[1]) if len(sc) > 1 else None,
            "schiri": info[0] if len(info) > 0 else "",
            "bewerb": info[1] if len(info) > 1 else "",
            "ort": info[2] if len(info) > 2 else "",
            "logo_heim": save_img(logos[0], logo_name(logos[0])) if len(logos) > 0 else None,
            "logo_gast": save_img(logos[1], logo_name(logos[1])) if len(logos) > 1 else None,
        })
    return out


def kader(page):
    out, gruppe = [], ""
    box = page.find(string=re.compile("Mannschaftskader"))
    if not box:
        return out
    for el in box.find_parent().find_all_next(["div"]):
        cls = el.get("class") or []
        if cls and cls[0] in ("teamPageHeader", "teamPageHeaderGrey"):
            g = txt(el)
            if not g.startswith("Spielberechtigt"):
                break
            gruppe = g.replace("Spielberechtigt ", "")
        elif cls and cls[0] == "teamPageHeaderSmall" and txt(el).startswith("Saison"):
            break
        elif (el.get("onclick") or "").startswith("window.location='player.php"):
            link = re.search(r"playerid=(\d+)", el.get("onclick") or "")
            nr = el.select_one(".teamPagePlayerNumber")
            nm = el.select_one(".teamPagePlayerName")
            img = el.select_one("img.teamPagePlayerPicture")
            pid = link.group(1) if link else None
            out.append({"id": pid, "nr": txt(nr), "name": txt(nm), "gruppe": gruppe,
                        "foto": save_img(img.get("src"), "spieler_" + pid) if img and pid else None})
    # doppelte Einträge entfernen
    seen, res = set(), []
    for p in out:
        k = (p["id"], p["name"])
        if k not in seen and p["name"]:
            seen.add(k); res.append(p)
    return res


def spieler_statistik(p, season_q):
    if not p["id"]:
        return
    try:
        d = get(f"player.php?playerid={p['id']}&{season_q}")
        m = re.search(r"Gesamtstatistik Spiele (\d+) Tore (\d+) Blaue Karten (\d+) Rote Karten (\d+)", txt(d))
        if m:
            p["spiele"], p["tore"], p["blau"], p["rot"] = map(int, m.groups())
    except Exception as e:
        print("Spieler", p["id"], e, file=sys.stderr)


def tabelle(link):
    page = get(link)
    rows = []
    for r in page.select(".divTableRowTableContent"):
        c = [txt(x) for x in r.select(".tableContentVerticalAlign") if "mobileOnly" not in (x.get("class") or [])]
        if len(c) >= 10 and c[1].isdigit():
            rows.append({"platz": int(c[1]), "team": c[2], "sp": num(c[3]), "s": num(c[4]), "u": num(c[5]),
                         "n": num(c[6]), "tore": c[7], "diff": num(c[8]), "pkt": num(c[9])})
            img = r.find("img", src=re.compile("logo", re.I))
            rows[-1]["logo"] = save_img(img["src"], logo_name(img["src"])) if img else None
    return rows


def torschuetzen(link):
    """Saisontore je Spieler-ID aus der Liga-Statistik."""
    page = get(link)
    res = {}
    for row in page.select(".divTableRow"):
        m = re.search(r"playerid=(\d+)", row.get("onclick") or "")
        last = row.select_one(".divTableLastCellCenterBold")
        if m and last and last.get_text(strip=True).isdigit():
            res[m.group(1)] = int(last.get_text(strip=True))
    return res


def main():
    team = get(f"team.php?teamid={TEAM_ID}")
    tab_link = team.select_one('a[href*="teams.php"]')["href"]
    season_q = re.search(r"(division=\d+&seasonid=\d+)", tab_link).group(1)
    data = {"stand": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M"),
            "quelle": BASE + f"team.php?teamid={TEAM_ID}"}
    pic = team.find("img", src=re.compile(r"pictures/pic/Teambereich_"))
    data["team"] = {"name": "1.FC St.Peter", "foto": save_img(pic["src"], "mannschaft") if pic else None}
    data["spiele"] = spiele(team)
    data["kader"] = kader(team)
    for p in data["kader"]:
        spieler_statistik(p, season_q)
    data["tabelle"] = tabelle(tab_link)
    stat_link = team.select_one('a[href*="players.php"]')
    tore = torschuetzen(stat_link["href"]) if stat_link else {}
    for p in data["kader"]:
        p["saisontore"] = tore.get(p["id"], 0)
    me = next((r for r in data["tabelle"] if "St.Peter" in r["team"]), None)
    m = re.search(r"(Liga [IV]+\w*)", txt(team))
    data["saison"] = {"liga": m.group(1) if m else "", **({k: me[k] for k in ("platz", "sp", "s", "u", "n", "pkt")} if me else {})}
    j = re.search(r"Saison (\d{4})", txt(team))
    if j:
        data["saison"]["jahr"] = j.group(1)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    old = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    # Angaben, die es auf der HFL-Seite nicht gibt, aus der alten Datei übernehmen
    data["team"] = {**old.get("team", {}), **{k: v for k, v in data["team"].items() if v}}
    for k, v in old.items():
        data.setdefault(k, v)
    if "jahr" not in data["saison"] and "jahr" in old.get("saison", {}):
        data["saison"]["jahr"] = old["saison"]["jahr"]
    oldlogo = {r["team"]: r.get("logo") for r in old.get("tabelle", [])}
    for r in data["tabelle"]:
        r["logo"] = r.get("logo") or oldlogo.get(r["team"])
    # nur schreiben, wenn sich inhaltlich etwas geändert hat
    if {k: v for k, v in old.items() if k != "stand"} == {k: v for k, v in data.items() if k != "stand"}:
        print("Keine Änderungen auf hflgraz.at")
        return
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("hfl.json aktualisiert:", len(data["spiele"]), "Spiele,", len(data["kader"]), "Spieler")


if __name__ == "__main__":
    main()
