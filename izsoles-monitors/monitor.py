#!/usr/bin/env python3
"""
Izsoļu / pārdošanas monitors.

Avoti (sk. SOURCES zemāk):
  * Possessor — izsoļu saraksts https://www.possessor.gov.lv/lv/auctions
  * Possessor — jaunumi (tikai tie, kuros minēta izsole / pārdošana / kapitāldaļas u.tml.)
  * LVĢMC Vides centrs — sadaļa "Izsoles" https://videscentrs.lvgmc.lv/lapas/izsoles
    (nekustamā un kustamā manta; dati no lapas JSON API)
  * LVĢMC Vides centrs — jaunumi (tikai ar atslēgvārdiem)
  * Rīgas, Cēsu, Jūrmalas, Tukuma un Ropažu pašvaldības — e-izsoļu portāls
    izsoles.ta.gov.lv (rīkotājs = pašvaldība, filtrs pēc reģiona) un pašvaldību
    mājaslapu izsoļu sadaļas (sk. MUNICIPAL_SOURCES)

Katru reizi savāc ierakstus, salīdzina ar state.json, jaunos ieraksta
new_items.md un sagatavo e-pastu (email.html, email_subject.txt).
"""
import hashlib
import html as htmllib
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / "state.json"
REPORT_FILE = HERE / "new_items.md"
EMAIL_FILE = HERE / "email.html"
SUBJECT_FILE = HERE / "email_subject.txt"

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# Atslēgvārdi jaunumu filtrēšanai (meklē virsrakstā un tekstā, bez reģistra)
NEWS_KEYWORDS = re.compile(
    r"izsol|atsavin|pārdo|pārdoš|izpārdo|daļu pārdo|akciju pārdo|"
    r"kustam\w* mant|nekustam\w* īpašum|pirkuma piedāvājum|"
    r"iznomā|nomas tiesīb|nomas izsol|nomas pieteikum|nodod nomā|telpu nom|zemes nom",
    re.I,
)


# ---------------------------------------------------------------- palīgi
def get(url: str, retries: int = 4, data: bytes | None = None, headers: dict | None = None,
        opener=None) -> str:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers={
                "User-Agent": UA, "Accept-Language": "lv,en;q=0.5", **(headers or {})})
            with (opener or urllib.request.build_opener()).open(req, timeout=60) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(text or "")).strip()


def strip_html(h: str) -> str:
    return norm(BeautifulSoup(h or "", "html.parser").get_text(" "))


def soup_main(html: str) -> BeautifulSoup:
    s = BeautifulSoup(html, "html.parser")
    for t in s(["script", "style", "noscript", "header", "footer", "nav"]):
        t.decompose()
    return s


# ---------------------------------------------------------------- avoti
# Katra funkcija atgriež {unikāls_id: {"title": ..., "url": ...}}

def possessor_auctions():
    base = "https://www.possessor.gov.lv/lv/auctions"
    s = soup_main(get(base))
    items = {}
    for a in s.find_all("a", href=True):
        href = a["href"].split("#")[0]
        if not re.match(r"^(https://www\.possessor\.gov\.lv)?/lv/auctions/[^/?]+$", href):
            continue
        url = urljoin(base, href)
        text = norm(a.get_text(" "))
        if url not in items or len(text) > len(items[url]["title"]):
            items[url] = {"title": text, "url": url}
    if not items and "Rāda 0" not in s.get_text():
        raise RuntimeError("izsoļu sarakstā netika atrasts neviens ieraksts — "
                           "iespējams, mainījusies lapas struktūra")
    return items


def possessor_news(seen: dict):
    base = "https://www.possessor.gov.lv/jaunumi"
    s = soup_main(get(base))
    items = {}
    for li in s.select("li.news-item"):
        a = li.find("a", href=True)
        if not a:
            continue
        url = urljoin(base, a["href"])
        title = norm(li.get_text(" ")).replace("Lasīt vairāk", "").strip()
        items[url] = {"title": title, "url": url}
    if not items:
        raise RuntimeError("jaunumu sarakstā netika atrasts neviens ieraksts")
    # Jaunu rakstu tekstu ielādē un pārbauda atslēgvārdus
    for url, it in items.items():
        if url in seen:
            it["relevant"] = seen[url].get("relevant", False)
            continue
        art = soup_main(get(url))
        art = art.select_one("section.wysiwyg") or art.select_one(".formatedtext") or art
        body = norm(art.get_text(" "))
        it["relevant"] = bool(NEWS_KEYWORDS.search(it["title"] + " " + body))
    return items


NOTICE_HEAD = re.compile(r"privatiz|atsavin|izsol|pārdo|nom[aāu]|iznomā|apstiprināt\w* noteikum", re.I)


def possessor_notices():
    """Sadaļa 'Paziņojumi' (privatizācija, atsavināšana, noma u.c.) — brīvs teksts.
    Ieraksti = katra jēgpilna rindkopa + katrs dokuments (zem tuvākās rindkopas)."""
    base = ("https://www.possessor.gov.lv/darbibas-jomas/"
            "zemesgabali-un-nekustama-ipasuma-objekti/pazinojumi")
    s = soup_main(get(base))
    w = s.select_one("section.wysiwyg")
    if w is None:
        raise RuntimeError("netika atrasts paziņojumu teksts — iespējams, mainījusies lapas struktūra")
    for t in w.select("aside, h1"):  # sānu izvēlne "Blakuslapas" un lapas virsraksts
        t.decompose()
    items, heading = {}, "Paziņojumi"
    for el in w.find_all(["p", "li", "h2", "h3", "h4", "h5"]):
        if el.find(["p", "li"]):  # tikai "lapu" elementi, lai teksts neatkārtotos
            continue
        txt = norm(el.get_text(" "))
        links = [a for a in el.find_all("a", href=True)
                 if not a["href"].startswith(("mailto:", "tel:", "#"))]
        # Paziņojuma virsraksts: teikums par privatizāciju / izsoli / nomu u.tml.,
        # nevis uzskaitījuma punkts ("1) ...") vai paskaidrojošs teksts
        if (len(txt) >= 40 and not re.match(r"^\d+[).]", txt)
                and NOTICE_HEAD.search(txt)):
            heading = txt
            key = "text:" + hashlib.sha1(txt.encode()).hexdigest()[:16]
            items[key] = {"title": txt[:400], "url": base}
        for a in links:
            url = urljoin(base, a["href"])
            items.setdefault(url, {
                "title": f"{heading[:220]} — {norm(a.get_text(' ')) or 'dokuments'}",
                "group": heading[:220],
                "url": url,
            })
    if not items and "nav paziņojumu" not in norm(w.get_text(" ")).lower():
        raise RuntimeError("paziņojumu sadaļā netika atrasts neviens ieraksts")
    return items


# ---------------------------------------------------------------- pašvaldības

TA = "https://izsoles.ta.gov.lv/"
TA_PUBLISHER_MUNICIPALITY = "001bb9df-e480-4e83-b88f-44f30a3618a8"  # "Pašvaldība"


def ta_portal(region: str):
    """Elektronisko izsoļu vietne (Tiesu administrācija): aktīvās izsoles, kuru
    rīkotājs ir pašvaldība un īpašums atrodas norādītajā reģionā."""
    import http.cookiejar
    from urllib.parse import urlencode

    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    get(TA, opener=opener)  # sesijas sīkdatne
    form = urlencode({"publisher_id": TA_PUBLISHER_MUNICIPALITY, "region": region,
                      "auction_state": "active", "init-search": "on"}).encode()
    html = get(TA, data=form, opener=opener)
    items, page = {}, 1
    while True:
        s = BeautifulSoup(html, "html.parser")
        if s.select_one("form.search_form") is None:
            raise RuntimeError("izsoļu portāla lapa neizskatās kā gaidīts")
        rows = s.select("table tbody tr")
        for r in rows:
            a = r.select_one(".auction-list-address a[href]")
            if not a:
                continue
            cell = lambda c: norm(r.select_one(c).get_text(" ")) if r.select_one(c) else ""
            desc = strip_html(htmllib.unescape(cell(".auction-info .hidden") or ""))
            title = (f"{norm(a.get_text(' '))} — {cell('.__type')}, sākumcena "
                     f"{cell('.__start_price')}, noslēgums {cell('.__end_time')}"
                     f" ({cell('.__stage')} izsole). {desc[:180]}")
            items[a["href"]] = {"title": title, "url": a["href"]}
        pages = [int(x["href"].rstrip("/").rsplit("/", 1)[1])
                 for x in s.select(".pagination a[href]") if re.search(r"/\d+/?$", x["href"])]
        page += 1
        if not rows or page > max(pages, default=1) or page > 30:
            break
        html = get(f"{TA}{page}", opener=opener)
    return items


def riga_id(category: int):
    """Rīgas pašvaldības Īpašuma departaments (id.riga.lv) — sludinājumu API."""
    body = json.dumps({"per_page": 100, "order_by": "post_date", "order": "DESC",
                       "directory_id": 32665, "directory_legacy_id": 1, "host_page": 11527,
                       "categories": [category], "skip_markers": 1}).encode()
    d = json.loads(get("https://id.riga.lv/wp-json/w2dc/v1/directory/search/listings",
                       data=body, headers={"Content-Type": "application/json"}))
    if "listings" not in d:
        raise RuntimeError("id.riga.lv API atbilde neizskatās kā gaidīts")
    return {l["permalink"]: {"title": norm(l["title"]), "url": l["permalink"]}
            for l in d["listings"]}


def site_links(url: str, pattern: str):
    """Pašvaldības mājaslapas izsoļu saraksts: visas saites, kas atbilst `pattern`."""
    s = soup_main(get(url))
    items = {}
    for a in s.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        text = norm(a.get_text(" "))
        if re.search(pattern, href) and len(text) >= 10:
            if href not in items or len(text) > len(items[href]["title"]):
                items[href] = {"title": text, "url": href}
    if not items:
        raise RuntimeError(f"{url}: netika atrasts neviens ieraksts — "
                           "iespējams, mainījusies lapas struktūra")
    return items


MUNICIPAL_SOURCES = [
    ("Rīga — e-izsoļu portāls", lambda: ta_portal("7")),
    ("Rīga — Īpašuma departaments: izsludinātās pārdošanas izsoles", lambda: riga_id(136)),
    ("Rīga — Īpašuma departaments: plānotās pārdošanas izsoles", lambda: riga_id(137)),
    ("Rīga — Īpašuma departaments: nomas izsoles", lambda: riga_id(135)),
    ("Cēsu novads — e-izsoļu portāls", lambda: ta_portal("30")),
    ("Cēsu novads — izsoles (cesis.lv)", lambda: site_links(
        "https://www.cesis.lv/lv/pasvaldiba/informacija/izsoles/",
        r"cesis\.lv/lv/pasvaldiba/informacija/izsoles/[^/?#]+/?$")),
    ("Jūrmala — e-izsoļu portāls", lambda: ta_portal("4")),
    ("Jūrmala — izsoles (jurmala.lv)", lambda: site_links(
        "https://www.jurmala.lv/lv/izsoles", r"jurmala\.lv/lv/katalogs/[^/?#]+$")),
    ("Tukuma novads — e-izsoļu portāls", lambda: ta_portal("108")),
    ("Tukuma novads — izsoles (tukums.lv)", lambda: site_links(
        "https://www.tukums.lv/lv/jaunumi?category%5B310%5D=310",
        r"tukums\.lv/lv/jaunums/[^/?#]+$")),
    ("Ropažu novads — e-izsoļu portāls", lambda: ta_portal("89")),
    ("Ropažu novads — izsoles (ropazi.lv)", lambda: site_links(
        "https://www.ropazi.lv/lv/izsolu-katalogs", r"ropazi\.lv/lv/node/\d+$")),
    ("Ropažu novads — nodod atsavināšanai (ropazi.lv)", lambda: site_links(
        "https://www.ropazi.lv/lv/jaunumi?category%5B2808%5D=2808",
        r"ropazi\.lv/lv/jaunums/[^/?#]+$")),
]


LVGMC = "https://videscentrs.lvgmc.lv"


GENERIC = re.compile(r"^(pielikumi|dokumenti|izsoles (noteikumi|nolikums|rezultāti)|"
                     r"izsole norisinās|izsoles norisinās|izsoles sākums|kustamo mantu apskatīt)", re.I)


def lvgmc_auctions():
    """Sadaļa 'Izsoles'. Ieraksts = katrs dokuments (saite) zem sava izsoles virsraksta.
    Jauna izsole vienmēr nāk ar jauniem dokumentiem (sludinājums, noteikumi ...)."""
    data = json.loads(get(f"{LVGMC}/data/tekstu_lapas?url=izsoles"))
    if not data:
        raise RuntimeError("API neatgrieza datus par sadaļu 'Izsoles'")
    items = {}
    for sec in data:
        blocks = [sec.get("teksts") or ""]
        for it in sec.get("items") or []:
            blocks.append(it.get("teksts") or "")
            for ak in it.get("akordeoni_items") or []:
                blocks.append(f"<p><strong>{ak.get('nosaukums') or ''}</strong></p>")
                blocks.append(ak.get("teksts") or "")
        s = BeautifulSoup("".join(blocks), "html.parser")
        heading = sec.get("nosaukums") or ""
        for p in s.find_all(["p", "li", "h1", "h2", "h3", "h4", "div"], recursive=True):
            txt = norm(p.get_text(" "))
            if not txt:
                continue
            links = p.find_all("a", href=True)
            # Virsraksts = garāks teksts bez dokumentu saitēm (vai ar saiti uz izsoļu portālu)
            if (len(txt) >= 20 and not GENERIC.match(txt)
                    and (not links or all("izsoles.ta.gov.lv" in l["href"] for l in links))):
                heading = txt
            for l in links:
                href = l["href"].strip()
                if "izsoles.ta.gov.lv" in href and href.rstrip("/").endswith("ta.gov.lv"):
                    continue
                url = urljoin(LVGMC + "/", href)
                key = "lvgmc-doc:" + url
                items.setdefault(key, {
                    "title": f"{sec.get('nosaukums')}: {heading[:220]} — {norm(l.get_text(' ')) or 'dokuments'}",
                    "group": heading[:220],
                    "url": url,
                })
    if not items:
        raise RuntimeError("sadaļā 'Izsoles' netika atrasts neviens dokuments")
    return items


def lvgmc_news(seen: dict):
    data = json.loads(get(f"{LVGMC}/data/jaunumi?valoda=lv-LV"))
    if not data:
        raise RuntimeError("jaunumu API neatgrieza datus")
    items = {}
    for n in data:
        url = f"{LVGMC}/jaunumi/{n['id']}"
        title = norm(n.get("virsraksts"))
        body = strip_html(n.get("teksts"))
        items[url] = {"title": f"{n.get('pub_datums', '')[:10]} {title}", "url": url,
                      "relevant": bool(NEWS_KEYWORDS.search(title + " " + body))}
    return items


SOURCES = [
    ("Possessor — izsoles", possessor_auctions, False),
    ("Possessor — jaunumi par pārdošanu", possessor_news, True),
    ("Possessor — paziņojumi (privatizācija, atsavināšana, noma)", possessor_notices, False),
    ("LVĢMC Vides centrs — izsoles", lvgmc_auctions, False),
    ("LVĢMC Vides centrs — jaunumi par pārdošanu", lvgmc_news, True),
] + [(name, fn, False) for name, fn in MUNICIPAL_SOURCES]


# ---------------------------------------------------------------- galvenais
def main():
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    report, errors = [], []
    sections, err_html, current_auctions = [], [], []

    for name, fn, takes_seen in SOURCES:
        first_run = name not in state
        seen = state.setdefault(name, {})
        try:
            items = fn(seen) if takes_seen else fn()
        except Exception as e:  # noqa: BLE001
            errors.append(f"- **{name}**: {e}")
            err_html.append((name, str(e)))
            continue
        if fn is possessor_auctions:
            current_auctions = list(items.values())

        new = []
        for key, it in items.items():
            if key not in seen:
                seen[key] = {"title": it["title"], "first_seen": today}
                if "relevant" in it:
                    seen[key]["relevant"] = it["relevant"]
                if it.get("relevant", True):
                    new.append(it)

        if first_run:
            print(f"[{name}] pirmā palaišana — saglabāti {len(items)} ieraksti, paziņojums netiek sūtīts")
            continue
        if not new:
            continue

        report.append(f"### {name}\n")
        groups = {}
        for it in new:
            groups.setdefault(it.get("group"), []).append(it)
        for group, its in groups.items():
            if group:  # LVĢMC: viens izsoles virsraksts + tā jaunie dokumenti
                report.append(f"- **{group}**")
                report += [f"  - [{it['title'].rsplit(' — ', 1)[-1]}]({it['url']})" for it in its]
            else:
                report += [f"- [{it['title'][:200]}]({it['url']})" for it in its]
        report.append("")
        sections.append((name, groups))

    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                          encoding="utf-8")

    body = []
    if report:
        body.append("## Jauni izsoļu / pārdošanas ieraksti\n")
        body += report
    if errors:
        body.append("## Brīdinājumi (lapu neizdevās pārbaudīt)\n")
        body += errors
    REPORT_FILE.write_text("\n".join(body), encoding="utf-8")
    print("\n".join(body) or "Nekā jauna.")
    write_email(sections, err_html, current_auctions)


def write_email(sections, errors, current_auctions):
    e = htmllib.escape
    n_new = sum(len(its) for _, g in sections for its in g.values())
    date = datetime.now(timezone.utc).strftime("%d.%m.%Y")
    if sections:
        subject = f"Izsoļu monitors {date}: jauni ieraksti ({len(sections)} avotos)"
    else:
        subject = f"Izsoļu monitors {date}: šonedēļ nekā jauna"
    if errors:
        subject += " — ir brīdinājumi"

    h = ['<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.45;color:#222">',
         f"<h2 style='margin:0 0 12px'>Izsoļu monitors — {date}</h2>"]
    if sections:
        h.append("<h3>🔔 Jauni ieraksti kopš iepriekšējās pārbaudes</h3>")
        for name, groups in sections:
            h.append(f"<p style='margin:14px 0 4px'><b>{e(name)}</b></p><ul style='margin-top:0'>")
            headings = {g for g in groups if g}
            for group, its in groups.items():
                if group:
                    h.append(f"<li>{e(group)}<ul>")
                    h += [f"<li><a href='{e(it['url'])}'>{e(it['title'].rsplit(' — ', 1)[-1])}</a></li>"
                          for it in its]
                    h.append("</ul></li>")
                else:
                    h += [f"<li><a href='{e(it['url'])}'>{e(it['title'][:300])}</a></li>"
                          for it in its if it["title"][:220] not in headings]
            h.append("</ul>")
    else:
        h.append("<p>Šonedēļ jaunu izsoļu, pārdošanas vai nomas sludinājumu nav.</p>")

    if current_auctions:
        h.append("<h3>Possessor aktuālās izsoles</h3><ul>")
        for it in current_auctions:
            t = it["title"].replace("Uzzināt vairāk", "").strip()
            h.append(f"<li><a href='{e(it['url'])}'>{e(t)}</a></li>")
        h.append("</ul>")

    if errors:
        h.append("<h3>⚠️ Brīdinājumi</h3><ul>")
        h += [f"<li><b>{e(n)}</b>: {e(m)}</li>" for n, m in errors]
        h.append("</ul>")

    h.append("<p style='color:#777;font-size:12px;margin-top:20px'>Pārbaudītās lapas: "
             "possessor.gov.lv (izsoles, jaunumi, paziņojumi), "
             "videscentrs.lvgmc.lv (izsoles, jaunumi), izsoles.ta.gov.lv (Rīgas, Cēsu, Jūrmalas, "
             "Tukuma, Ropažu pašvaldību izsoles), id.riga.lv, cesis.lv, jurmala.lv, tukums.lv, "
             "ropazi.lv.</p></div>")
    EMAIL_FILE.write_text("\n".join(h), encoding="utf-8")
    SUBJECT_FILE.write_text(subject, encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
