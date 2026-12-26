#!/usr/bin/env python3
"""Termine für Kleinberghofen aus den PDFs der PV-Erdweg-Terminseite laden."""

import base64
import datetime
import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

PAGE_URL = "https://www2.erzbistum-muenchen.de/pfarrei/pv-erdweg/cont/60087"
BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / ".termine_cache"
OUT_FILE = BASE_DIR / "termine.json"
ICS_FILE = BASE_DIR / "termine.ics"
TARGET = "Kleinberghofen"

# Nextcloud-Freigabe "Oma Monitor Kirchekalender" (öffentlich, Upload per WebDAV)
NC_TOKEN = "rJgdY3yY3bZYmAY"
NC_WEBDAV_URL = "https://cloud.bergerhq.de/public.php/webdav/termine.ics"
ICS_URL = f"https://cloud.bergerhq.de/public.php/dav/files/{NC_TOKEN}/termine.ics"

WHOLE_PARISH = re.compile(r"firmung|paulusbote|pfarrverbandsgottesdienste", re.I)
LOC_CODES = {
    "Erdw": "Erdweg",
    "Arnb": "Arnbach",
    "Eish": "Eisenhofen",
    "Gbgh": "Großberghofen",
    "Hirtl": "Hirtlbach",
    "Kbgh": "Kleinberghofen",
    "Walk": "Walkertshofen",
    "Weik": "Unterweikertshofen",
    "Wels": "Welshofen",
    "Ptbg": "Petersberg",
    "Dachau": "Dachau",
}
CODE_RE = re.compile(
    r"(?:\*+)?(" + "|".join(LOC_CODES) + r")\s+(\d{1,2})[:.](\d{2})\b"
)
DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+|$)")
TABLE_ROW_RE = re.compile(
    r"^(?P<loc>.+?)\s+(?:Mo|Di|Mi|Do|Fr|Sa|So)\s+"
    r"(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4}),\s*"
    r"(?P<h>\d{1,2})(?::(?P<min>\d{2}))?\s*Uhr\s+(?P<title>.*)$"
)
HEADER_DATE_RE = re.compile(r"^(\d{1,2})(?:\.?/(\d{1,2}))?\.(\d{1,2})\.(\d{2,4})$")
EKO_ROW_RE = re.compile(r"^(\d{1,2})[:.](\d{2})\s*(?:Uhr\s+)?(.*)$")
EKO_SECTION_HINTS = (
    "Vorstellungsgottesdienst", "Vorstellung im", "Weggottesdienst",
    "Stellproben", "Erstkommunionfeiern",
)


def join_lines(text, extra):
    if not text:
        return extra
    if text.endswith("-") and len(text) > 1 and text[-2] != " ":
        return text[:-1] + extra
    return text + " " + extra


def event(date, hour, minute, location, title):
    return {
        "date": date,
        "time": f"{int(hour):02d}:{minute}",
        "location": location,
        "title": title.strip(),
    }


def short_title(title):
    """Kurzer Titel fürs Display; Intentionen und Zusätze passen nicht auf den Screen."""
    t = title.replace(" (mit Kommunionausteilung)", "").strip()
    t = re.split(r"\s+[–-]\s+f\.\s", t)[0].strip()
    if t.startswith("Weggottesdienst"):
        return "Weggottesdienst"
    if "mit Jahresabschluss" in t:
        return "Jahresabschlussgottesdienst"
    if t == "Anna-Naßl Gedenktag":
        return "Anna-Naßl-Gedenktag"
    if t == "Stellproben":
        return "Stellprobe Erstkommunion"
    if t == "Erstkommunionfeiern":
        return "Erstkommunionfeier"
    if t.startswith("Pfarrheim: \"") and " - " in t:
        t = t.rsplit(" - ", 1)[1].strip()
    if t.startswith("Eucharistiefeier,"):
        t = t.replace("Eucharistiefeier, anschl.", "Eucharistiefeier mit")
    if len(t) > 34:
        cut = t[:33].rsplit(" ", 1)[0].rstrip(" ,;:-")
        t = cut + "…"
    return t


def parse_anzeiger_text(text):
    """Gottesdienstanzeiger: Datum am Zeilenanfang, Ort-Kürzel + Uhrzeit, Fortsetzungszeilen."""
    lines = text.splitlines()
    dated = [len(l) - len(l.lstrip()) for l in lines if DATE_RE.match(l.strip())]
    if not dated:
        return []
    base_indent = min(dated)
    events = []
    cur_date = None
    cur_event = None
    for line in lines:
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if not stripped:
            cur_event = None
            continue
        dm = DATE_RE.match(stripped)
        if dm:
            y, m, d = dm.group(3), int(dm.group(2)), int(dm.group(1))
            cur_date = f"{y}-{m:02d}-{d:02d}"
            rest = stripped[dm.end():]
            matches = list(CODE_RE.finditer(rest))
            cur_event = None
            for i, match in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) else len(rest)
                cur_event = event(
                    cur_date, match.group(2), match.group(3),
                    LOC_CODES[match.group(1)],
                    " ".join(rest[match.end():end].split()),
                )
                events.append(cur_event)
            continue
        if cur_date:
            matches = list(CODE_RE.finditer(stripped))
            if matches and matches[0].start() == 0:
                cur_event = None
                for i, match in enumerate(matches):
                    end = matches[i + 1].start() if i + 1 < len(matches) else len(stripped)
                    cur_event = event(
                        cur_date, match.group(2), match.group(3),
                        LOC_CODES[match.group(1)],
                        " ".join(stripped[match.end():end].split()),
                    )
                    events.append(cur_event)
                continue
        if cur_event is not None and indent >= base_indent + 8:
            cur_event["title"] = join_lines(cur_event["title"], " ".join(stripped.split()))
            continue
        cur_event = None
    return events


def parse_anzeiger(path):
    import pdfplumber

    events = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            events.extend(parse_anzeiger_text(page.extract_text(layout=True) or ""))
    return events


def parse_table(text):
    """Tabelle mit Ort / Wochentag Datum, Uhrzeit / weitere Infos (Patrozinium, Dorffest)."""
    events = []
    cur_event = None
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            cur_event = None
            continue
        m = TABLE_ROW_RE.match(line)
        if not m:
            if cur_event is not None:
                cur_event["title"] = join_lines(cur_event["title"], line)
            continue
        minute = m.group("min") or "00"
        cur_event = event(
            f"{m.group('y')}-{int(m.group('m')):02d}-{int(m.group('d')):02d}",
            m.group("h"), minute, m.group("loc").strip(), m.group("title"),
        )
        events.append(cur_event)
    return events


def _expand_abbr(title):
    title = re.sub(r"\bWGF\b", "Wort-Gottes-Feier", title)
    return re.sub(r"\bPV-GD\b", "Pfarrverbandsgottesdienst", title)


def parse_grid(path):
    """Sonntagsgottesdienstplan: Raster Orte x Datumsspalten."""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        page_height = page.height
        words = [w for w in page.extract_words() if w["text"].strip("-")]
    rows = sorted(
        [w for w in words if w["text"] in LOC_CODES and w["x0"] < 60],
        key=lambda w: w["top"],
    )
    if not rows:
        return []
    first_top = rows[0]["top"]
    last_top = rows[-1]["top"]
    header = [w for w in words if 50 < w["top"] < first_top - 5
              and HEADER_DATE_RE.match(w["text"])]
    header.sort(key=lambda w: (w["x0"] + w["x1"]) / 2)
    cols = []
    for w in header:
        m = HEADER_DATE_RE.match(w["text"])
        day1 = int(m.group(1))
        day2 = int(m.group(2)) if m.group(2) else None
        month = int(m.group(3))
        year = int(m.group(4))
        if year < 100:
            year += 2000
        # "05./06.12.2026" gilt für Samstag und Sonntag -> beide Tage eintragen
        days = [day1] + ([day2] if day2 else [])
        dates = [f"{year:04d}-{month:02d}-{day:02d}" for day in days]
        cols.append(((w["x0"] + w["x1"]) / 2, dates))
    if not cols:
        return []
    centers = [c[0] for c in cols]
    bounds = [(centers[i] + centers[i + 1]) / 2 for i in range(len(centers) - 1)]
    row_tops = [r["top"] for r in rows]
    bottom_limit = last_top + 30

    def column_of(x):
        ci = 0
        while ci < len(bounds) and x > bounds[ci]:
            ci += 1
        return ci

    # Fußnoten unter dem Raster (z. B. "*Weggottesdienst"), Spalte über x-Position
    legend_top = min(
        [w["top"] for w in words if w["top"] > last_top and w["text"] in ("WGF", "LKM")]
        or [page_height]
    )
    footnote_words = [w for w in words if bottom_limit < w["top"] < legend_top]
    footnote_lines = {}
    for w in footnote_words:
        ci = column_of((w["x0"] + w["x1"]) / 2)
        footnote_lines.setdefault((ci, round(w["top"], 1)), []).append(w)
    footnotes = {}
    for (ci, _), line_words in sorted(footnote_lines.items()):
        line_words.sort(key=lambda w: w["x0"])
        text = " ".join(w["text"] for w in line_words).lstrip("*")
        prev = footnotes.get(ci, "")
        # Im PDF umgebrochene Wörter wie "Weggottesdie" + "nst" zusammenziehen
        if prev and text.islower() and len(text) <= 3:
            footnotes[ci] = prev + text
        else:
            footnotes[ci] = join_lines(prev, text)

    cells = {}
    for w in words:
        if w["top"] < first_top - 2 or w["top"] > bottom_limit or w["x0"] < 55:
            continue
        ri = 0
        for i, top in enumerate(row_tops):
            if w["top"] >= top - 2:
                ri = i
        cell_lines = cells.setdefault(
            (ri, column_of((w["x0"] + w["x1"]) / 2), round(w["top"], 1)), []
        )
        cell_lines.append(w)

    events = []
    cell_groups = {}
    for (ri, ci, top), ws in sorted(cells.items()):
        cell_groups.setdefault((ri, ci), []).append((top, ws))
    for (ri, ci), lines in sorted(cell_groups.items()):
        text = ""
        for _, ws in lines:
            ws.sort(key=lambda w: w["x0"])
            text = join_lines(text, " ".join(w["text"] for w in ws))
        time_match = re.search(r"\b(\d{1,2})[:.](\d{2})\b", text)
        if not time_match:
            continue
        after = text[time_match.end():].strip()
        star = after.startswith("*")
        after = after.lstrip("*").strip()
        footnote = footnotes.get(ci, "")
        if star and footnote and footnote not in after:
            after = f"{after} ({footnote})" if after else footnote
        title = _expand_abbr(" ".join(after.split())) or "Gottesdienst"
        loc = LOC_CODES[rows[ri]["text"]]
        for date in cols[ci][1]:
            events.append(
                event(date, time_match.group(1), time_match.group(2), loc, title)
            )
    return events


def parse_erstkommunion(path):
    """Erstkommunion-Fahrplan: linke Spalte Rubrik, Mitte Datum(se), rechts Uhrzeit + Ort."""
    import pdfplumber

    events = []
    with pdfplumber.open(path) as pdf:
        year = None
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if year is None:
                ym = re.search(r"Erstkommunion\s+(\d{4})", page_text)
                year = int(ym.group(1)) if ym else datetime.date.today().year
            words = sorted(page.extract_words(), key=lambda w: (w["top"], w["x0"]))
            lines = []
            for w in words:
                if lines and abs(lines[-1][0] - w["top"]) <= 3:
                    lines[-1][1].append(w)
                else:
                    lines.append([w["top"], [w]])
            section = ""
            current_dates = []
            pending_start = None
            pending_entries = []

            def emit(entries, dates):
                for hour, minute, loc in entries:
                    for d in dates:
                        events.append(event(d, hour, minute, loc, section))

            for _, ws in lines:
                ws.sort(key=lambda w: w["x0"])
                left = " ".join(w["text"] for w in ws if w["x1"] < 200).strip()
                date_text = " ".join(w["text"] for w in ws if 200 <= w["x0"] < 340).strip()
                entry_text = " ".join(w["text"] for w in ws if w["x0"] >= 340).strip()
                if left:
                    if any(hint in left for hint in EKO_SECTION_HINTS):
                        section = left
                    elif section:
                        section = join_lines(section, left)
                entries_here = []
                em = EKO_ROW_RE.match(entry_text)
                if em and "Pfarrzentrum" not in entry_text:
                    entries_here.append(
                        (em.group(1), em.group(2), " ".join(em.group(3).split()))
                    )
                full = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", date_text)
                partial = re.search(r"(\d{1,2})\.(\d{1,2})\.", date_text)
                day_und = re.search(r"(?<!\d)(\d{1,2})\.\s*und\b", date_text)
                made_date = None
                if full:
                    y = int(full.group(3))
                    y += 2000 if y < 100 else 0
                    made_date = datetime.date(y, int(full.group(2)), int(full.group(1)))
                    if "und" in date_text and not pending_start and made_date:
                        # "Sonntag 31.01. und" (selten) wird wie ein Start behandelt
                        pending_start = made_date
                        made_date = None
                elif partial:
                    y = year
                    made = datetime.date(y, int(partial.group(2)), int(partial.group(1)))
                    if "und" in date_text:
                        pending_start = made
                    else:
                        made_date = made
                elif day_und:
                    pending_start = (int(day_und.group(1)), None, None)
                if pending_start is not None and made_date is not None:
                    if isinstance(pending_start, tuple):
                        day, month, y = pending_start
                        start = datetime.date(
                            y or made_date.year, month or made_date.month, day
                        )
                    else:
                        start = pending_start
                    current_dates = [start.isoformat(), made_date.isoformat()]
                    pending_start = None
                    all_entries = pending_entries + entries_here
                    pending_entries = []
                    emit(all_entries, current_dates)
                    continue
                if made_date is not None:
                    current_dates = [made_date.isoformat()]
                if entries_here:
                    if pending_start is not None:
                        pending_entries.extend(entries_here)
                    else:
                        emit(entries_here, current_dates)
    return events


def parse_pdf(path):
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    if "Fahrplan für die Vorbereitungszeit" in text:
        return "erstkommunion", parse_erstkommunion(path)
    if "Sonntags-Gottesdienst-Plan" in text:
        return "grid", parse_grid(path)
    if "Datum u. Uhrzeit" in text:
        return "table", parse_table(text)
    return "anzeiger", parse_anzeiger(path)


def fetch_links():
    req = urllib.request.Request(PAGE_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        page = response.read().decode("utf-8", "replace")
    links = []
    for href, inner in re.findall(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', page, re.S):
        title = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        if WHOLE_PARISH.search(title):
            continue
        url = urllib.parse.urljoin(PAGE_URL, html.unescape(href))
        links.append((title, url))
    return links


def download(url, dest):
    # shortcut: media-IDs sind unveränderlich, daher reicht der Dateiname als Cache-Schlüssel
    if dest.exists():
        return
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as response:
        dest.write_bytes(response.read())


def ics_escape(text):
    return (text.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def fold_ics_line(line):
    data = line.encode("utf-8")
    if len(data) <= 75:
        return line
    parts = []
    limit = 75
    while len(data) > limit:
        cut = limit
        while cut > 0:
            try:
                piece = data[:cut].decode("utf-8")
                break
            except UnicodeDecodeError:
                cut -= 1
        parts.append(piece)
        data = data[cut:]
        limit = 74  # Fortsetzungszeilen beginnen mit einem Leerzeichen
    parts.append(data.decode("utf-8"))
    return "\r\n ".join(parts)


def build_ics(events, today=None):
    today = today or datetime.date.today()
    tz = ZoneInfo("Europe/Berlin")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//slideshow-screen//Pfarrtermine Kleinberghofen//DE",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Pfarrtermine Kleinberghofen",
        "X-WR-TIMEZONE:Europe/Berlin",
    ]
    for item in events:
        if item["date"] < today.isoformat():
            continue
        summary = item.get("summary") or short_title(item["title"])
        start_local = datetime.datetime.fromisoformat(
            f"{item['date']}T{item['time']}:00"
        ).replace(tzinfo=tz)
        end_local = start_local + datetime.timedelta(hours=1)
        start = start_local.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        end = end_local.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        uid_hash = hashlib.sha1(
            f"{item['date']}|{item['time']}|{summary}".encode("utf-8")
        ).hexdigest()[:12]
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid_hash}@pv-erdweg-kleinberghofen",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start}",
            f"DTEND:{end}",
            f"SUMMARY:{ics_escape(summary)}",
            f"LOCATION:{ics_escape(item['location'])}",
            f"DESCRIPTION:{ics_escape(item['title'])}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold_ics_line(line) for line in lines) + "\r\n"


def upload_ics(data):
    auth = base64.b64encode(f"{NC_TOKEN}:".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        NC_WEBDAV_URL,
        data=data,
        method="PUT",
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "text/calendar; charset=utf-8",
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        if response.status not in (200, 201, 204):
            raise RuntimeError(f"Nextcloud-Upload fehlgeschlagen: HTTP {response.status}")


def main():
    CACHE_DIR.mkdir(exist_ok=True)
    priority = {"anzeiger": 4, "erstkommunion": 3, "table": 2, "grid": 1}
    by_key = {}
    for title, url in fetch_links():
        path = CACHE_DIR / url.rsplit("/", 1)[-1]
        try:
            download(url, path)
            kind, parsed = parse_pdf(path)
        except Exception as exc:
            print(f"Warnung: {title}: {exc}", file=sys.stderr)
            continue
        for item in parsed:
            if item["location"] != TARGET:
                continue
            item["source"] = title
            item["url"] = url
            item["summary"] = short_title(item["title"])
            key = (item["date"], item["time"])
            if key not in by_key or priority[kind] > by_key[key][0]:
                by_key[key] = (priority[kind], item)
    events = [item for _, item in sorted(by_key.values(), key=lambda x: (x[1]["date"], x[1]["time"]))]
    OUT_FILE.write_text(json.dumps(events, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ics = build_ics(events)
    ICS_FILE.write_bytes(ics.encode("utf-8"))
    upload_status = "hochgeladen"
    try:
        upload_ics(ics.encode("utf-8"))
    except Exception as exc:
        upload_status = f"Upload-Fehler: {exc}"
        print(f"Warnung: Nextcloud-Upload: {exc}", file=sys.stderr)
    print(f"{len(events)} Termine für {TARGET} -> {OUT_FILE.name}, {ICS_FILE.name} ({upload_status})")
    print(f"ICS: {ICS_URL}")
    rows = [("Datum", "Zeit", "Termin")] + [
        (item["date"], item["time"], item["summary"])
        for item in events if item["date"] >= datetime.date.today().isoformat()
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(3)]
    for r in rows:
        print(f"{r[0]:<{widths[0]}}  {r[1]:<{widths[1]}}  {r[2]}")


if __name__ == "__main__":
    main()
