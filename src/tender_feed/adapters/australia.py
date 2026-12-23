"""Australian feeds: AusTender, VendorPanel, buy.nsw, Tenders Tasmania and NT Quotations and Tenders Online.

Each list path was checked against the site's robots.txt on 2026-10-09; paths a robots file disallows
are never requested.
"""

import datetime as dt
import html
import json
import re
import urllib.parse
from zoneinfo import ZoneInfo

from ..errors import FeedError
from ..match import keyword_hits
from ..normalise import STATE_CODES, add_note, close_fields, date_only, one_line, parse_rfc822, record, strip_tags
from .common import Context, parse_json, parse_rss, require_marker

MONTH_NUM = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
# Zone abbreviations NT pages print. AEST maps to Brisbane (no daylight saving) and AEDT to Sydney.
AU_ABBR = {"aest": "Australia/Brisbane", "aedt": "Australia/Sydney", "acst": "Australia/Darwin", "acdt": "Australia/Adelaide",
           "awst": "Australia/Perth"}
# AusTender close-time labels. "ACT Local Time" is Canberra, which keeps Sydney time.
ATM_ZONES = {"act local time": "Australia/Sydney", "nsw local time": "Australia/Sydney", "vic local time": "Australia/Melbourne",
             "qld local time": "Australia/Brisbane", "sa local time": "Australia/Adelaide", "wa local time": "Australia/Perth",
             "tas local time": "Australia/Hobart", "nt local time": "Australia/Darwin"}


def au_date(day: str, month: str, year: str) -> dt.date | None:
    """A calendar date from day/month/year strings, or None when they do not form a real date (31/02/2026)."""
    try:
        return dt.date(int(year), int(month), int(day))
    except ValueError:
        return None


def au_close(day: str, month: str, year: str, hh: str | None = None, mm: str | None = None, ampm: str | None = None,
             zone: str | None = None) -> dict:
    """Close fields from date parts. ``zone`` is an IANA name, or None when the source states no zone."""
    d = au_date(day, month, year)
    if d is None:
        return close_fields(f"{day}/{month}/{year}", "unparsed")
    if hh is None:
        return {"close": d.isoformat(), "close_date": d.isoformat(), "close_zone": zone or "not stated"}
    h = int(hh) % 12 + (12 if ampm.upper() == "PM" else 0) if ampm else int(hh)
    naive = dt.datetime(d.year, d.month, d.day, h, int(mm or 0))
    if zone:
        return {"close": naive.replace(tzinfo=ZoneInfo(zone)).isoformat(timespec="minutes"), "close_date": d.isoformat(),
                "close_zone": zone}
    return {"close": naive.isoformat(timespec="minutes"), "close_date": d.isoformat(), "close_zone": "not stated"}


def adapt_austender(ctx: Context) -> list[dict]:
    """AusTender RSS, enriched from each keyword-qualified notice's ATM page.

    The RSS carries only title, link, description, guid and pubDate, so agency, close time and zone,
    category and location come from the detail page, read for at most ``austender_detail_limit`` items.
    """
    url = "https://www.tenders.gov.au/public_data/rss/rss.xml"
    data, _, _ = ctx.fetch.get("austender", "austender-rss.xml", url)
    out = []
    for it in parse_rss(data, "AusTender RSS"):
        title = it.findtext("title") or ""
        link = (it.findtext("link") or "").strip()
        guid = link.rstrip("/").split("/")[-1]
        # Titles start with the ATM id, then ": ". Some agencies' ids are "<agency>/<number>", so the part
        # before the slash names the agency (kept as a note until the detail page gives the agency itself).
        atm_id = title.split(":")[0]
        agency_prefix = atm_id.split("/")[0] if "/" in atm_id else None
        desc = strip_tags(it.findtext("description") or "")
        out.append(record("austender", "AusTender", external_id=guid, title=title, country="aus-unknown",
                          published=date_only(parse_rfc822(it.findtext("pubDate"))), url=link,
                          match_text=f"{title}\n{desc}", note=f"agency prefix {agency_prefix}" if agency_prefix else None))
    limit = int(ctx.profile.get("austender_detail_limit", 40))
    enriched = 0
    for rec in out:
        inc, exc = keyword_hits(rec["match_text"], ctx.profile)
        if len(inc) < int(ctx.profile.get("min_keyword_hits", 1)) or exc or enriched >= limit:
            continue
        enriched += 1
        try:
            page, _, final = ctx.fetch.get("austender", f"austender-detail-{rec['external_id']}.html", rec["url"])
        except FeedError as exc_:
            rec["note"] = f"detail page not read: {exc_}"
            continue
        austender_detail(rec, page.decode("utf-8", "replace"), final)
    return out


def austender_detail(rec: dict, page: str, final_url: str) -> None:
    """Fill agency, category, close, location and closed state from an ATM detail page."""
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    flat = html.unescape(re.sub(r"<[^>]+>", "|", body))
    flat = re.sub(r"\s*\|[\s|]*", " | ", flat)  # "Label | : | value | next"
    closed = "ShowClosed" in (final_url or "") or "Closed ATM View" in flat

    def field(label: str) -> str | None:
        m = re.search(re.escape(label) + r" \| : \| (.*?) \|", flat)
        return one_line(m.group(1)) if m else None

    agency = field("Agency")
    if agency:
        rec["buyer"] = agency
    cat = field("Category")
    if cat:
        rec["categories"] = ["UNSPSC:" + c.strip().split(" ")[0] for c in cat.split(",") if c.strip()][:5]
        rec["match_text"] += "\n" + cat
    desc = field("Description")
    if desc:
        rec["match_text"] += "\n" + desc
    m = re.search(r"Close Date & Time \| : \| (\d{1,2}-[A-Za-z]{3}-\d{4} \d{1,2}:\d{2} [ap]m) \| \(([^)]+)\)", flat)
    if m:
        zone_label = m.group(2).strip()
        zname = ATM_ZONES.get(zone_label.lower())
        naive = dt.datetime.strptime(m.group(1).upper(), "%d-%b-%Y %I:%M %p")
        if zname:
            rec.update(close_fields(naive.replace(tzinfo=ZoneInfo(zname)).isoformat(), f"{zname} ({zone_label})"))
        else:
            rec.update(close_fields(naive.isoformat(), f"{zone_label} (unmapped)"))
    loc = re.search(r"Location \| : \| (.*?) \|", flat)
    if loc:
        parts = [p.strip().lower() for p in loc.group(1).split(",") if p.strip()]
        states = [p for p in parts if p in STATE_CODES]
        rec["country"] = states[0] if len(parts) == 1 and len(states) == 1 else "aus-unknown"
        add_note(rec, f"location {loc.group(1).strip()}")
    if closed:
        rec["closed_at_source"] = True
        add_note(rec, "source shows Closed ATM View")


def adapt_vendorpanel(ctx: Context) -> list[dict]:
    """VendorPanel public tenders: every open tender, keyword-screened on its title like every feed.

    The listing page carries a session id that the data endpoint needs. List data only: the close zone
    and full scope are on each tender's public preview page.
    """
    home, _, _ = ctx.fetch.get("vendorpanel", "vendorpanel-home.html", "https://www.vendorpanel.com.au/publictenders.aspx")
    sm = re.search(r'sessionId:\s*"(-?\d+)"', home.decode("utf-8", "replace"))
    if not sm:
        raise FeedError("VendorPanel: public listing configuration (sessionId) not found in the page")
    flt = {"affiliateChannelId": -1, "regionOfServiceId": "-1", "profileGroupId": "-1", "txtFilter": "", "panelIds": []}
    out, start = [], 0
    while True:
        form = {"draw": start // 100 + 1, "start": start, "length": 100,
                "search[value]": json.dumps(flt) + "| sortBy displayEndDate asc", "search[regex]": "false",
                "columns[0][data]": "", "columns[0][searchable]": "true", "columns[0][orderable]": "false",
                "columns[1][data]": "function", "columns[1][name]": "PublicTender",
                "columns[1][searchable]": "false", "columns[1][orderable]": "false"}
        data, _, _ = ctx.fetch.get("vendorpanel", f"vendorpanel-p{start // 100 + 1}.json",
                                   f"https://www.vendorpanel.com.au/pubt.axd?aid=dataTableFetch&sid={sm.group(1)}", method="POST",
                                   body=urllib.parse.urlencode(form).encode(),
                                   headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
        j = parse_json(data, "VendorPanel dataTableFetch", "data")
        if j.get("error"):
            raise FeedError(f"VendorPanel: endpoint error: {j['error']}")
        rows = j.get("data") or []
        for v in rows:
            h = v.get("html", "")
            name = re.search(r"""class=["']tenderName["'][^>]*>(.*?)</""", h, re.S)
            fields = {strip_tags(a).rstrip(":"): strip_tags(b) for a, b in
                      re.findall(r'<span[^>]*>(.*?)</span>\s*<span[^>]*>(.*?)</span>', h, re.S)}
            prev = re.search(r"(/PublicTenderPreviewPop\.aspx\?id=[A-Za-z0-9]+)", h)
            cm = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})(?:\s+(\d{1,2}):(\d{2})\s*(AM|PM))?", fields.get("Closing", ""))
            if cm:  # "13 Oct 2026 05:00 PM", no zone on the list page
                day, month_name, year, hh, mm, ampm = cm.groups()
                close = au_close(day, str(MONTH_NUM.get(month_name[:3].lower(), 0)), year, hh=hh, mm=mm, ampm=ampm)
            else:
                close = close_fields(None)
            title = strip_tags(html.unescape(name.group(1))) if name else ""
            out.append(record(
                "vendorpanel", "VendorPanel", external_id=f"VP{v.get('id')}", title=title, buyer=fields.get("Issued by"),
                country="aus-unknown", url=("https://www.vendorpanel.com.au" + prev.group(1)) if prev else None,
                note="close zone is on the public preview, not the list", match_text=title, **close))
        if not rows or start + len(rows) >= int(j.get("recordsFiltered") or 0) or start >= 2000:
            break
        start += len(rows)
    return out


def adapt_buynsw(ctx: Context) -> list[dict]:
    """buy.nsw open opportunity RSS (robots.txt disallows only /search)."""
    url = "https://buy.nsw.gov.au/opportunity/rss"
    data, _, _ = ctx.fetch.get("buynsw", "buynsw-rss.xml", url)
    out = []
    for it in parse_rss(data, "buy.nsw RSS"):
        title = it.findtext("title") or ""
        link = (it.findtext("link") or "").strip()
        desc = strip_tags(it.findtext("description") or "")
        cat = (it.findtext("category") or "").strip()
        close_t = parse_rfc822(it.findtext("closeDate"))
        if close_t is not None and close_t.tzinfo is None:
            # The feed labels times AEST/AEDT, which email.utils does not know; both are NSW (Sydney) civil time.
            close_t = close_t.replace(tzinfo=ZoneInfo("Australia/Sydney"))
        m = re.search(r"\s-\s([A-Za-z0-9][A-Za-z0-9./_-]*\d[A-Za-z0-9./_-]*)\s*$", title)
        out.append(record(
            "buynsw", "buy.nsw", external_id=(m.group(1) if m else (it.findtext("guid") or link)), title=title,
            buyer=it.findtext("agency"), country="nsw", published=date_only(parse_rfc822(it.findtext("pubDate"))), url=link,
            categories=["buy.nsw:" + cat] if cat else [], notice_type="scheme" if "/scheme/" in link else "opportunity",
            match_text=f"{title}\n{desc}\n{cat.replace('-', ' ')}",
            **(close_fields(close_t.isoformat(), "Australia/Sydney") if close_t else close_fields(None))))
    return out


def adapt_tas(ctx: Context) -> list[dict]:
    """Tasmanian Government Tenders open list. robots.txt allows /OpenForBids/; /Tender/ is never requested.

    Rows are grouped under "Closes:" headings, so each tender takes the close of the heading above it.
    """
    base = "https://www.tenders.tas.gov.au"
    data, _, _ = ctx.fetch.get("tas", "tas-open.html", base + "/OpenForBids/List/Public/ClosingDate")
    page = data.decode("utf-8", "replace")
    # The list page has no page-specific class on its table (observed 2026-10-09), so the markers are the
    # page's own navigation link to this list and the table body. A maintenance page that happens to hold
    # a table carries no such link and fails the feed instead of reading as zero tenders.
    require_marker(page, "/OpenForBids/List/Public/ClosingDate", "Tenders Tasmania list")
    require_marker(page, "<tbody", "Tenders Tasmania list")
    out, close = [], None
    for chunk in re.split(r"(?=<tr)", page[page.find("<tbody"):]):
        cm = re.search(r"Closes:\s*(\d{1,2})/(\d{1,2})/(\d{4}),\s*at\s*(\d{1,2}):(\d{2})\s*(AM|PM)", chunk, re.I)
        if cm:
            day, month, year, hh, mm, ampm = cm.groups()
            close = au_close(day, month, year, hh=hh, mm=mm, ampm=ampm, zone="Australia/Hobart")
            continue
        lm = re.search(r'<a href="(/OpenForBids/Details/(\d+))">(.*?)</a>', chunk, re.S)
        if not lm:
            continue
        cells = re.findall(r"<td[^>]*>(.*?)</td>", chunk, re.S)
        unspsc = re.search(r"UNSPSC Category:\s*([^<]+)", chunk)
        opened = strip_tags(cells[3]) if len(cells) > 3 else ""
        om = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", opened)
        opened_date = au_date(om.group(1), om.group(2), om.group(3)) if om else None
        title = strip_tags(html.unescape(lm.group(3)))
        ref = re.search(r"\(([^()]*\d[^()]*)\)\s*$", title)
        out.append(record(
            "tas", "Tenders Tasmania", external_id=(ref.group(1) if ref else "TAS-" + lm.group(2)), title=title,
            buyer=strip_tags(cells[2]) if len(cells) > 2 else None, country="tas",
            published=opened_date.isoformat() if opened_date else None, url=base + lm.group(1),
            categories=["UNSPSC:" + one_line(unspsc.group(1))] if unspsc else [],
            match_text=f"{title}\n{unspsc.group(1) if unspsc else ''}", **(close or close_fields(None))))
    return out


def adapt_nt(ctx: Context) -> list[dict]:
    """NT Quotations and Tenders Online current list, read through the page's own results request (the site has no robots.txt)."""
    base = "https://tendersonline.nt.gov.au"
    out, page_no, total = [], 1, None
    while True:
        data, _, _ = ctx.fetch.get("nt", f"nt-current-p{page_no}.html",
                                   f"{base}/Tender/SearchResults/Current?page={page_no}&size=20")
        page = data.decode("utf-8", "replace")
        if total is None:
            require_marker(page, "data-total-records=", "NT tenders list")
            tm = re.search(r'data-total-records="(\d+)"', page)
            total = int(tm.group(1)) if tm else 0
        cards = re.split(r'(?=<div class="tender-card">)', page)[1:]
        for c in cards:
            link = re.search(r'<a href="(/Tender/Details/(\d+)[^"]*)">(.*?)</a>', c, re.S)
            if not link:
                continue
            num = re.search(r'tender-card__tender-number">\s*(.*?)\s*</p>', c, re.S)
            agency = re.search(r'tender-card__agency-text">(.*?)</p>', c, re.S)
            desc = re.search(r'tender-card__description-text[^>]*>(.*?)</div>', c, re.S)
            cat = re.search(r'general-badge me-auto">\s*(.*?)\s*</p>', c, re.S)
            cl = re.search(r"Closing\s+(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})\s*(AM|PM)\s*([A-Z]{3,4})?", c)
            ident = re.sub(r"^(Quote|Quotation|Tender|EOI|Panel)\s+", "", strip_tags(num.group(1)) if num else "").strip()
            title = strip_tags(html.unescape(link.group(3)))
            text = strip_tags(html.unescape(desc.group(1))) if desc else ""
            category = strip_tags(cat.group(1)) if cat else ""
            if cl:  # "Closing 02/11/2026 02:00 PM ACST"; a missing abbreviation means Darwin time
                day, month, year, hh, mm, ampm, abbr = cl.groups()
                zone = AU_ABBR.get((abbr or "").lower(), "Australia/Darwin")
                close = au_close(day, month, year, hh=hh, mm=mm, ampm=ampm, zone=zone)
            else:
                close = close_fields(None)
            out.append(record(
                "nt", "NT QTOL", external_id=ident or "NT-" + link.group(2), title=title,
                buyer=strip_tags(agency.group(1)) if agency else None, country="nt", url=base + link.group(1),
                categories=["NT:" + category] if category else [], match_text=f"{title}\n{text}\n{category}", **close))
        if not cards or len(out) >= total or page_no >= 20:
            break
        page_no += 1
    return out
