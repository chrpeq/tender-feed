"""Feed registry. Each adapter takes a Context and returns normalised records (see normalise.record).

An adapter raises FeedError when its feed cannot be read; the runner records that and carries on with
the other feeds. Registry order is the order of the status table and of candidates in the digest.
"""

from collections.abc import Callable
from typing import NamedTuple

from .australia import adapt_austender, adapt_buynsw, adapt_nt, adapt_tas, adapt_vendorpanel
from .canada import adapt_canadabuys
from .common import Context
from .europe import adapt_ted, adapt_uk_cf, adapt_uk_fts
from .multilateral import adapt_aiib, adapt_worldbank
from .pacific import adapt_gets, adapt_kiribati, adapt_vanuatu


class Feed(NamedTuple):
    id: str
    source: str
    label: str
    adapter: Callable[[Context], list[dict]]
    enabled_by_default: bool = True


FEEDS: dict[str, Feed] = {f.id: f for f in (
    Feed("austender", "AusTender", "AusTender RSS", adapt_austender),
    Feed("vendorpanel", "VendorPanel", "VendorPanel public tenders, all open", adapt_vendorpanel),
    Feed("buynsw", "buy.nsw", "buy.nsw open opportunity RSS", adapt_buynsw),
    Feed("tas", "Tenders Tasmania", "Tasmanian Government Tenders open list", adapt_tas),
    Feed("nt", "NT QTOL", "NT Quotations and Tenders Online current list", adapt_nt),
    Feed("worldbank", "World Bank", "World Bank procurement notices API", adapt_worldbank),
    Feed("gets", "GETS", "GETS NZ RSS", adapt_gets),
    Feed("aiib", "AIIB", "AIIB project procurement RSS", adapt_aiib),
    Feed("uk-fts", "Find a Tender", "UK Find a Tender OCDS", adapt_uk_fts),
    Feed("uk-cf", "Contracts Finder", "UK Contracts Finder OCDS", adapt_uk_cf),
    Feed("ted", "TED", "EU TED API v3", adapt_ted),
    Feed("vanuatu", "Vanuatu CTB", "Vanuatu Central Tender Board RSS", adapt_vanuatu),
    Feed("kiribati", "Kiribati", "Kiribati procurement RSS", adapt_kiribati),
    Feed("canadabuys", "CanadaBuys", "CanadaBuys open tender CSV", adapt_canadabuys, enabled_by_default=False),
)}

__all__ = ["FEEDS", "Feed", "Context"]
