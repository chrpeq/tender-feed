"""Development-bank feeds: World Bank procurement notices API and AIIB project procurement RSS."""

import datetime as dt
import re
import urllib.parse

from ..normalise import close_fields, country_code, date_only, parse_rfc822, record, strip_tags
from .common import Context, parse_json, parse_rss

WB_FIELDS = ("id,notice_type,noticedate,notice_status,submission_deadline_date,submission_deadline_time,project_ctry_name,"
             "project_id,project_name,bid_reference_no,bid_description,procurement_group,procurement_method_name,"
             "contact_organization,regionname")


def adapt_worldbank(ctx: Context) -> list[dict]:
    """World Bank procnotices, two queries per region: requests for expression of interest and consulting services.

    Observed API behaviour: ``regionname`` must match exactly (``East Asia And Pacific``, capital A in
    And); ``countryshortname`` and ``countrycode`` are ignored as filters. The deadline carries no zone
    (it is the borrower's local time). Contract award notices are dropped.
    """
    cfg = ctx.profile.get("worldbank", {})
    regions = cfg.get("regions", ["East Asia And Pacific", "South Asia"])
    base = "https://search.worldbank.org/api/v2/procnotices"
    seen: dict[str, dict] = {}
    for region in regions:
        slug = re.sub(r"[^a-z0-9]+", "-", region.lower()).strip("-")
        for kind, extra, rows in (("reoi", {"notice_type": "Request for Expression of Interest"}, cfg.get("reoi_rows", 150)),
                                  ("consulting", {"procurement_group": "CS"}, cfg.get("consulting_rows", 100))):
            q = {"format": "json", "rows": str(rows), "regionname": region, "srt": "noticedate", "order": "desc", "fl": WB_FIELDS}
            q.update(extra)
            data, _, _ = ctx.fetch.get("worldbank", f"worldbank-{slug}-{kind}.json", base + "?" + urllib.parse.urlencode(q))
            notices = parse_json(data, "World Bank API", "procnotices")["procnotices"]
            if isinstance(notices, dict):
                notices = list(notices.values())
            for n in notices or []:
                if not isinstance(n, dict) or not n.get("id"):
                    continue
                if (n.get("notice_type") or "").lower().startswith("contract award"):
                    continue
                seen.setdefault(n["id"], n)
    out = []
    for nid, n in seen.items():
        dd = (n.get("submission_deadline_date") or "")[:10]
        tm = (n.get("submission_deadline_time") or "").strip()
        close = (f"{dd}T{tm}" if re.fullmatch(r"\d{1,2}:\d{2}", tm) else dd) if dd else None
        cf = close_fields(close, "borrower local time, zone not stated" if close else None)
        try:  # noticedate may be absent, a JSON null or an unexpected shape; none of those fails the feed
            pub = dt.datetime.strptime(n.get("noticedate") or "", "%d-%b-%Y").date().isoformat()
        except (TypeError, ValueError):
            pub = None
        out.append(record(
            "worldbank", "World Bank", external_id=nid,
            title=f"{n.get('bid_description') or ''} — {n.get('project_name') or ''}".strip(" —"),
            buyer=n.get("contact_organization"), country=country_code(n.get("project_ctry_name")), published=pub,
            url=f"https://projects.worldbank.org/en/projects-operations/procurement-detail/{nid}",
            categories=[f"WB:{n.get('procurement_group')}"] if n.get("procurement_group") else [],
            notice_type=n.get("notice_type"), note=f"project {n.get('project_id')}; {n.get('project_ctry_name')}",
            match_text=f"{n.get('bid_description') or ''}\n{n.get('project_name') or ''}", **cf))
    return out


def adapt_aiib(ctx: Context) -> list[dict]:
    """AIIB project procurement RSS. No close or agency in the feed; the country is the document path segment after _download/."""
    url = "https://www.aiib.org/en/rss/aiib-project-procurements-rss.xml"
    data, _, _ = ctx.fetch.get("aiib", "aiib-rss.xml", url)
    out = []
    for it in parse_rss(data, "AIIB RSS"):
        link = (it.findtext("link") or "").strip()
        m = re.search(r"/_download/([^/]+)/", link)
        cname = urllib.parse.unquote(m.group(1)).replace("-", " ") if m else None
        title = it.findtext("title") or ""
        doc = urllib.parse.unquote(link.rstrip("/").split("/")[-1]) if link else ""
        out.append(record(
            "aiib", "AIIB", external_id=link, title=f"{title} — {doc}" if doc else title,
            buyer="AIIB-financed project; implementing agency not stated in feed", country=country_code(cname),
            published=date_only(parse_rfc822(it.findtext("pubDate"))), url=link,
            note=f"country from document path: {cname}" if cname else "country not stated",
            match_text=f"{title}\n{doc}\n{strip_tags(it.findtext('description') or '')}"))
    return out
