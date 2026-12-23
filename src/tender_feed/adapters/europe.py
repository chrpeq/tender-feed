"""UK and EU feeds: Find a Tender and Contracts Finder (OCDS) and the EU TED search API v3."""

import json
import re
import urllib.parse

from ..normalise import add_note, close_fields, iso_date, record
from .common import Context, parse_json


def ocds_categories(tender: dict) -> list[str]:
    codes = []
    c = tender.get("classification") or {}
    if c.get("scheme", "CPV").upper() == "CPV" and c.get("id"):
        codes.append("CPV:" + str(c["id"]))
    for ac in tender.get("additionalClassifications", []) or []:
        if ac.get("id"):
            codes.append("CPV:" + str(ac["id"]))
    for item in tender.get("items", []) or []:
        for ac in item.get("additionalClassifications", []) or []:
            if ac.get("id"):
                codes.append("CPV:" + str(ac["id"]))
    return list(dict.fromkeys(codes))


def ocds_text(tender: dict) -> str:
    c = tender.get("classification") or {}
    return "\n".join([tender.get("title") or "", tender.get("description") or "", c.get("description") or ""])


def adapt_uk_fts(ctx: Context) -> list[dict]:
    """Find a Tender OCDS release packages over the lookback window, following ``links.next``; latest release per notice."""
    since = ctx.lookback("uk-fts", 3)
    url = ("https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?"
           + urllib.parse.urlencode({"stages": "tender", "updatedFrom": f"{since.isoformat()}T00:00:00", "limit": "100"}))
    releases = []
    for page in range(1, int(ctx.profile.get("uk_fts_max_pages", 10)) + 1):
        data, _, _ = ctx.fetch.get("uk-fts", f"uk-fts-p{page}.json", url)
        doc = parse_json(data, "Find a Tender OCDS", "releases")
        releases.extend(doc.get("releases") or [])
        nxt = (doc.get("links") or {}).get("next")
        if not nxt:
            break
        url = nxt
    latest: dict[str, dict] = {}
    for r in releases:
        key = r.get("id") or r.get("ocid")
        if key and (key not in latest or (r.get("date") or "") > (latest[key].get("date") or "")):
            latest[key] = r
    out = []
    for rid, r in latest.items():
        t = r.get("tender") or {}
        out.append(record(
            "uk-fts", "Find a Tender", external_id=rid, title=t.get("title"), buyer=(r.get("buyer") or {}).get("name"),
            country="gbr", published=iso_date(r.get("date")), url=f"https://www.find-tender.service.gov.uk/Notice/{rid}",
            categories=ocds_categories(t), notice_type="tender", note=f"ocid {r.get('ocid')}",
            match_text=ocds_text(t), **close_fields((t.get("tenderPeriod") or {}).get("endDate"))))
    return out


def adapt_uk_cf(ctx: Context) -> list[dict]:
    """Contracts Finder OCDS search. It has no paging link and ignores ``page``, so a full 100-release response is flagged."""
    since = ctx.lookback("uk-cf", 3)
    url = ("https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search?"
           + urllib.parse.urlencode({"stages": "tender", "publishedFrom": since.isoformat(), "limit": "100"}))
    data, _, _ = ctx.fetch.get("uk-cf", "uk-cf.json", url)
    releases = parse_json(data, "Contracts Finder OCDS", "releases").get("releases") or []
    out = []
    for r in releases:
        t = r.get("tender") or {}
        notice_url = next((d["url"] for d in t.get("documents", []) or []
                           if d.get("documentType") == "tenderNotice" and d.get("url")), None)
        ext = notice_url.rstrip("/").split("/")[-1] if notice_url else (r.get("ocid") or r.get("id"))
        out.append(record(
            "uk-cf", "Contracts Finder", external_id=ext, title=t.get("title"), buyer=(r.get("buyer") or {}).get("name"),
            country="gbr", published=iso_date(t.get("datePublished") or r.get("date")),
            url=notice_url or f"https://www.contractsfinder.service.gov.uk/Notice/{ext}", categories=ocds_categories(t),
            notice_type="tender", note=f"ocid {r.get('ocid')}", match_text=ocds_text(t),
            **close_fields((t.get("tenderPeriod") or {}).get("endDate"))))
    if len(releases) >= 100:
        for rec in out:
            add_note(rec, "response hit the 100-release limit, window may be truncated")
    return out


TED_FIELDS = ["publication-number", "notice-title", "buyer-name", "buyer-country", "deadline-receipt-tender-date-lot",
              "deadline-receipt-request", "classification-cpv", "notice-type", "publication-date", "place-of-performance"]


def adapt_ted(ctx: Context) -> list[dict]:
    """EU TED v3 notice search (no key), competition notices in the profile's CPV prefixes over the lookback window.

    Without a publication-date clause and a sort the API returns 2016 notices first. A CPV code in the
    query matches its descendants. The English title is "Country – CPV label – original subject"; only the
    original subject is matched against keywords, so the English CPV label never counts as a keyword hit.
    """
    since = ctx.lookback("ted", 2)
    cpv = " ".join(str(p).ljust(8, "0") for p in ctx.profile.get("cpv_prefixes", ["71", "72", "90"]))
    query = (f"classification-cpv IN ({cpv}) AND publication-date>={since.strftime('%Y%m%d')} "
             f"AND form-type IN (competition) SORT BY publication-date DESC")
    notices: list[dict] = []
    total = None
    for page in range(1, int(ctx.profile.get("ted_max_pages", 12)) + 1):
        body = json.dumps({"query": query, "fields": TED_FIELDS, "limit": 250, "page": page,
                           "paginationMode": "PAGE_NUMBER"}).encode()
        data, _, _ = ctx.fetch.get("ted", f"ted-p{page}.json", "https://api.ted.europa.eu/v3/notices/search", method="POST",
                                   body=body, headers={"Content-Type": "application/json", "Accept": "application/json"})
        doc = parse_json(data, "TED API", "notices")
        batch = doc.get("notices") or []
        total = doc.get("totalNoticeCount", total)
        notices.extend(batch)
        if len(batch) < 250 or (total is not None and len(notices) >= total):
            break
    out = []
    for n in notices:
        pub = n.get("publication-number")
        titles = n.get("notice-title") or {}
        eng = titles.get("eng") or (next(iter(titles.values())) if titles else "")
        segs = [s.strip() for s in re.split(r"\s+–\s+", eng)]
        subject = segs[-1] if len(segs) >= 3 else eng
        label = " – ".join(segs[1:-1]) if len(segs) >= 3 else ""
        buyers = n.get("buyer-name") or {}
        bl = buyers.get("eng") or (next(iter(buyers.values())) if buyers else [])
        bc = n.get("buyer-country") or []
        place = [p for p in (n.get("place-of-performance") or []) if re.fullmatch(r"[A-Z]{3}", p)]
        country = (bc[0] if bc else (place[0] if place else "")).lower() or "unknown"
        deadlines = sorted(x for x in (n.get("deadline-receipt-tender-date-lot") or n.get("deadline-receipt-request") or []) if x)
        cpvs = list(dict.fromkeys(n.get("classification-cpv") or []))
        out.append(record(
            "ted", "TED", external_id=pub, title=eng, buyer=", ".join(bl) if isinstance(bl, list) else str(bl), country=country,
            published=iso_date(n.get("publication-date")), url=f"https://ted.europa.eu/en/notice/-/detail/{pub}",
            categories=["CPV:" + c for c in cpvs], notice_type=n.get("notice-type"),
            note=f"CPV label: {label}" if label else None, match_text=subject,
            **close_fields(deadlines[0] if deadlines else None)))
    if total is not None and len(notices) < total:
        for rec in out:
            add_note(rec, f"TED total {total} exceeds the {len(notices)} fetched (ted_max_pages)")
    return out
