"""New Zealand and Pacific feeds: GETS, Vanuatu Central Tender Board and the Kiribati national procurement portal."""

import datetime as dt
import re

from ..normalise import close_fields, date_only, one_line, parse_rfc822, record, strip_tags
from .common import Context, parse_rss

DC = "{http://purl.org/dc/elements/1.1/}"


def adapt_gets(ctx: Context) -> list[dict]:
    """GETS (NZ Government Electronic Tenders Service) RSS; the fields sit in an HTML table inside each description."""
    url = "https://www.gets.govt.nz/ExternalRSSFeed.htm"
    data, _, _ = ctx.fetch.get("gets", "gets-rss.xml", url)
    out = []
    for it in parse_rss(data, "GETS RSS"):
        d = it.findtext("description") or ""

        def cell(label: str) -> str:
            m = re.search(re.escape(label) + r":\s*(?:</b>)?\s*</td>\s*<td[^>]*>(.*?)</td>", d, re.S | re.I)
            return m.group(1) if m else ""

        rfx = strip_tags(cell("RFx ID"))
        close_raw = strip_tags(cell("Close date"))
        try:
            close_t = dt.datetime.strptime(close_raw, "%A, %d %B %Y %I:%M %p %z")
        except ValueError:
            close_t = None
        region = [strip_tags(r) for r in re.split(r"<br\s*/?>", cell("Region"), flags=re.I) if strip_tags(r)]
        country = "int" if region and all(r.lower() == "international" for r in region) else "nzl"
        cats = [c.text.split(" - ")[0].strip() for c in it.findall("category") if c.text]
        overview = strip_tags(cell("Overview"))
        link = (it.findtext("link") or "").strip()
        title = it.findtext("title") or ""
        if close_t:
            close = close_fields(close_t.isoformat(), None)
        else:
            close = close_fields(close_raw or None, "unparsed" if close_raw else None)
        buyer = it.findtext(DC + "creator") or strip_tags(cell("Organisation"))
        out.append(record(
            "gets", "GETS", external_id=rfx or link, title=title, buyer=buyer, country=country,
            published=date_only(parse_rfc822(it.findtext("pubDate"))), url=link,
            categories=["UNSPSC:" + c for c in cats], note=("region " + ", ".join(region)) if region else None,
            match_text=f"{title}\n{overview}\n" + " ".join(c.text or "" for c in it.findall("category")), **close))
    return out


def adapt_vanuatu(ctx: Context) -> list[dict]:
    """Vanuatu Central Tender Board RSS. No close is stated, so the profile's stale rule decides old items."""
    url = "https://ctb.gov.vu/en/tenders/actual-tenders?format=feed&type=rss"
    data, _, _ = ctx.fetch.get("vanuatu", "vanuatu-rss.xml", url)
    out = []
    for it in parse_rss(data, "Vanuatu CTB RSS"):
        link = (it.findtext("link") or "").strip()
        m = re.search(r"/(\d+)-[^/]*$", link)
        title = it.findtext("title") or ""
        out.append(record(
            "vanuatu", "Vanuatu CTB", external_id=m.group(1) if m else link, title=title,
            buyer="Government of Vanuatu (Central Tender Board listing)", country="vut",
            published=date_only(parse_rfc822(it.findtext("pubDate"))), url=link,
            match_text=f"{title}\n{strip_tags(it.findtext('description') or '')}"))
    return out


def adapt_kiribati(ctx: Context) -> list[dict]:
    """Kiribati procurement RSS: reference, ministry, closing time (UTC) and description from the item's Drupal fields."""
    url = "https://www.procurement.gov.ki/rss.xml"
    data, _, _ = ctx.fetch.get("kiribati", "kiribati-rss.xml", url)
    out = []
    for it in parse_rss(data, "Kiribati procurement RSS"):
        d = it.findtext("description") or ""

        def block(name: str) -> str:
            m = re.search(r'field--name-' + name + r'\b[^>]*>(.*?)(?=<div class="[^"]*field field--name-|$)', d, re.S)
            return m.group(1) if m else ""

        ref = it.findtext("title") or ""
        agency = strip_tags(block("body"))
        closing = re.search(r'datetime="([^"]+)"', block("field-closing-date"))
        desc = strip_tags(re.sub(r'<div class="field__label">.*?</div>', "", block("field-description"), flags=re.S))
        out.append(record(
            "kiribati", "Kiribati", external_id=ref.strip() or (it.findtext("link") or ""),
            title=f"{desc} ({ref})" if desc else ref,
            buyer=f"Government of Kiribati — {one_line(agency)}" if agency else "Government of Kiribati",
            country="kir", published=date_only(parse_rfc822(it.findtext("pubDate"))), url=(it.findtext("link") or "").strip(),
            match_text=f"{desc}\n{ref}", **close_fields(closing.group(1) if closing else None)))
    return out
