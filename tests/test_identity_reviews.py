import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from historyInfo import identityReviews
from historyInfo.hotelCatalog import DIRECTORY, EVENTS, listCatalogSites, readCatalogRecords, readCatalogDataset, saveCatalogRecord, syncCatalog


class HotelReviewTests(unittest.TestCase):
    def testExistingDatabaseMigratesAndReviewSurvivesOfflineRestart(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            def writeRows(source, rows):
                with (d/source).open("w", encoding="utf-8", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=rows[0])
                    writer.writeheader()
                    writer.writerows(rows)
            hotel = dict(site_id="site1", listed_name="Later name", county="Boone", street="81 Hotel Road")
            event = dict(event_id="event", county="Boone", street="81 Old Hotel Road", site_id="",
                         property_or_report_label="Original Inn")
            writeRows(DIRECTORY,[hotel])
            writeRows(EVENTS,[event])
            reviews = d / "review.json"
            with patch.object(identityReviews,"REVIEW_FILE",reviews):
                syncCatalog(d)
                self.assertEqual(len(readCatalogRecords(d)), 1)
                reviews.write_text(json.dumps([dict(hotel="Original Inn", county="Boone",siteId="site1",
                    note="Lender records the old and new street names.", documents=[dict(title="Loan exhibit 2",url="")],
                    records=[dict(source=EVENTS,id="event",anchors={"street":"81 Old Hotel Road"})])]))
                syncCatalog(d)
                source = next(r for r in readCatalogRecords(d,"site1") if r["source"]==EVENTS)
                self.assertIn("Loan exhibit 2",str(source["identityReview"]))
                self.assertEqual(listCatalogSites(d,"Original Inn")[0]["siteId"],"site1")
                self.assertEqual(readCatalogDataset(d,EVENTS)[1][0]["site_id"],"")
                (d/EVENTS).unlink()
                reviews.unlink()
                syncCatalog(d)
                self.assertEqual(readCatalogRecords(d),[])
                saved = saveCatalogRecord(d,source,{"street":"57 Another Road"})
                self.assertIsNone(saved["siteId"])
                self.assertNotIn("identityReview",readCatalogRecords(d)[0])
                saved = saveCatalogRecord(d,saved,{"street":event["street"]})
                self.assertEqual(saved["siteId"],"site1")
                # A newer source explicitly identifies a different site.
                writeRows(DIRECTORY,[hotel,dict(hotel,site_id="site2")])
                writeRows(EVENTS,[dict(event,site_id="site2")])
                syncCatalog(d)
                self.assertNotIn("identityReview", next(r for r in readCatalogRecords(d,"site2") if r["source"]==EVENTS))
