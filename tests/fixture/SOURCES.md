# Fixture responses

Every file in `live/` is named after the request key that the adapter asks the offline fetcher for (see
`Fetcher` in `src/tender_feed/fetch.py`). The files are of two kinds:

- **Recorded**: a real response fetched on 2026-10-09 from the public endpoint below, trimmed to a few
  notices so the tests stay small, then redacted: officer names, email addresses (including role
  mailboxes) and phone or fax numbers are replaced with `REDACTED`. The rest of each file is as received.
  Only portals whose published terms permit redistribution are kept as recordings; the terms and the
  attribution each requires are in [`NOTICE`](../../NOTICE).
- **Synthetic**: written for this repository in the shape of the portal's response (same format, same
  field names and markup the adapter reads, same number of notices as the recording it replaced), because
  the portal's terms do not permit redistribution of its material or the portal publishes no reuse terms.
  Every notice, identifier, agency, officer and address in a synthetic file is invented (identifiers carry
  an `EX` prefix or are all-zero GUIDs; contact addresses are marked as omitted). The request URL column
  shows the request the adapter makes; the synthetic file was not fetched from it. Table-2 is the one place
  that records why each portal's fixture is synthetic; `NOTICE` and the README point here.

**Table-1 Fixture sources**

| File | Kind | Request | Content |
|---|---|---|---|
| `austender-rss.xml` | synthetic | GET https://www.tenders.gov.au/public_data/rss/rss.xml | 4 items |
| `austender-detail-<guid>.html` (4 files) | synthetic | GET https://www.tenders.gov.au/Atm/Show/<guid> | ATM detail page layout; one is a Closed ATM View |
| `austender-detail-00000000-…-000000000001.html.url` | synthetic | final URL of that request after its redirect to `Atm/ShowClosed` | 1 line |
| `vendorpanel-home.html` | synthetic | GET https://www.vendorpanel.com.au/publictenders.aspx | the session id line only |
| `vendorpanel-p1.json` | synthetic | POST https://www.vendorpanel.com.au/pubt.axd?aid=dataTableFetch (all open tenders) | 3 rows; record counts 3 |
| `buynsw-rss.xml` | recorded | GET https://buy.nsw.gov.au/opportunity/rss | 4 items |
| `tas-open.html` | synthetic | GET https://www.tenders.tas.gov.au/OpenForBids/List/Public/ClosingDate | 2 closing groups, 3 tenders |
| `nt-current-p1.html` | synthetic | GET https://tendersonline.nt.gov.au/Tender/SearchResults/Current?page=1&size=20 | 3 cards; total 3 |
| `worldbank-<region>-<kind>.json` (4 files) | recorded | GET https://search.worldbank.org/api/v2/procnotices (two regions × REOI and consulting queries) | a subset of notices; `rows` set to the kept count |
| `gets-rss.xml` | recorded | GET https://www.gets.govt.nz/ExternalRSSFeed.htm | 3 items |
| `aiib-rss.xml` | synthetic | GET https://www.aiib.org/en/rss/aiib-project-procurements-rss.xml | 3 items |
| `uk-fts-p1.json` | recorded | GET https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?stages=tender | first 3 releases; links removed |
| `uk-cf.json` | recorded | GET https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search?stages=tender | 4 releases |
| `ted-p1.json` | recorded | POST https://api.ted.europa.eu/v3/notices/search | 4 notices; title languages reduced; links removed; `totalNoticeCount` set to 4 |
| `vanuatu-rss.xml` | synthetic | GET https://ctb.gov.vu/en/tenders/actual-tenders?format=feed&type=rss | 3 items |
| `kiribati-rss.xml` | synthetic | GET https://www.procurement.gov.ki/rss.xml | 3 items |
| `canadabuys.csv` | recorded | GET https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv | header and 3 rows |

`austender-detail-closed.html` (one level up) is a synthetic Closed ATM View page, used by the closed-page
unit test.

**Table-2 Why each synthetic portal is synthetic**

| Portal | Reason |
|---|---|
| AusTender | the portal's terms do not permit redistribution of its material (Terms of Use 5.4: Approach to Market material may not be reproduced or distributed without prior written approval) |
| VendorPanel | no published reuse terms |
| Tenders Tasmania | the portal's terms permit non-commercial reproduction only, which an MIT repository cannot honour |
| NT Quotations and Tenders Online | the portal's terms do not permit redistribution of its material (nt.gov.au copyright: no reproduction without an express Creative Commons licence; none is stated) |
| AIIB | the portal's terms do not permit redistribution of its material (personal, non-commercial use only; CC BY-NC-ND 3.0 IGO) |
| Vanuatu Central Tender Board | no published reuse terms |
| Kiribati Government procurement | no published reuse terms; the site footer reserves all rights |

The recorded notices remain the publishers' public data under the terms stated in `NOTICE`. The synthetic
files are this repository's own work under its MIT licence.
