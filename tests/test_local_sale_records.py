import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from classifier.storage import connect, saveSale, trainingSales
from historyInfo.localSaleRecords import readLocalSales, saveLocalSale


class LocalSaleRecordTests(unittest.TestCase):
    def testResearchMenuSaleKeepsItsOriginalAndModelIdentity(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)
            path = data / "hotels.sqlite3"
            with closing(connect(path)) as db, db:
                db.execute("INSERT INTO counties VALUES('21067','Fayette','Bluegrass')")
                db.execute("INSERT INTO sites(site_id,fips,name,street,city,zip5,origin) "
                           "VALUES('inn','21067','Inn','1 Main','Lexington','','manual')")
                db.commit()
                def addSale(period):
                    return saveSale(db, site_id="inn", fips="21067", name="Inn", street="1 Main",
                                    period=period, price=2_000_000, sqft=40_000, source="Deed book 1")
                eventId = addSale("2014-06-01")
                addSale("2019-08-20")
            sale, later = readLocalSales(data, "inn")
            with self.assertRaises(ValueError):
                saveLocalSale(data, sale, {"period": later["values"]["period"]})
            corrected = saveLocalSale(data, sale, {"price": "$2,050,000", "source": "Deed book 1, page 4"})
            self.assertEqual(corrected, readLocalSales(data, "inn")[0])
            self.assertEqual(float(corrected["original"]["price"]), 2_000_000)
            self.assertEqual(corrected["id"], eventId)
            with self.assertRaises(ValueError):
                saveLocalSale(data, sale, {"price": "1900000"})
            with closing(connect(path)) as db:
                labels = {s.event_id: s.price for s in trainingSales(db)}
                self.assertEqual(len(labels), 2)
                self.assertEqual(labels[eventId], 2_050_000)
