"""CanadaBuys open tender notice CSV (6.2 MB on 2026-10-09). Disabled by default; the profile enables it."""

import csv
import io
import re

from ..errors import FeedError
from ..normalise import close_fields, iso_date, record, strip_tags
from .common import Context

REQUIRED_COLUMNS = ("title-titre-eng", "referenceNumber-numeroReference", "tenderClosingDate-appelOffresDateCloture")


def adapt_canadabuys(ctx: Context) -> list[dict]:
    """CanadaBuys open tender notices, one CSV of every open notice (bilingual column names, UTF-8 with BOM).

    The adapter relies on the title, reference number and closing-date columns being present (REQUIRED_COLUMNS)
    and keeps rows whose status is ``Open``. The closing date carries no zone, so the close is recorded as
    stated and its zone as not stated.
    """
    url ="https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv"
    data, _, _ = ctx.fetch.get("canadabuys", "canadabuys.csv", url)
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise FeedError(f"CanadaBuys CSV parse error: {exc}") from None
    missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise FeedError(f"CanadaBuys CSV: expected columns missing: {', '.join(missing)}")
    out = []
    for r in rows:
        status = r.get("tenderStatus-appelOffresStatut-eng", "")
        if status and status.lower() != "open":
            continue
        title = r.get("title-titre-eng", "")
        desc = strip_tags(r.get("tenderDescription-descriptionAppelOffres-eng", ""))[:3000]
        cats = [("UNSPSC:" + c.strip()) for c in re.split(r"[\n,]", r.get("unspsc", "")) if c.strip()]
        out.append(record(
            "canadabuys", "CanadaBuys",
            external_id=r.get("referenceNumber-numeroReference") or r.get("solicitationNumber-numeroSollicitation"),
            title=title, buyer=r.get("contractingEntityName-nomEntitContractante-eng"), country="can",
            published=iso_date(r.get("publicationDate-datePublication")), url=r.get("noticeURL-URLavis-eng"),
            categories=cats, notice_type=r.get("noticeType-avisType-eng") or None,
            match_text=f"{title}\n{desc}\n{r.get('unspscDescription-eng', '')}",
            **close_fields(r.get("tenderClosingDate-appelOffresDateCloture") or None)))
    return out
