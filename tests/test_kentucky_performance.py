import csv
from datetime import date
from pathlib import Path
import tempfile
import unittest

from historyInfo.hotelCatalog import ANNUAL, DIRECTORY, SOURCE_DATES, syncCatalog
from pricing.kentuckyPerformance import kentuckyBenchmarks, STATE


class KentuckyOperatingDataTests(unittest.TestCase):
    def testKentuckyScopeBrandPeriodAndVintage(self):
        with tempfile.TemporaryDirectory() as name:
            d = Path(name)
            def writeRows(source, rows):
                with (d/source).open("w",encoding="utf-8",newline="") as f:
                    writer=csv.DictWriter(f,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)
            hotel = {"site_id":"ac","listed_name":"AC Hotel Louisville Downtown","county":"Jefferson"}
            writeRows(DIRECTORY,[hotel])
            r=dict(county="Jefferson",county_fips="21111",geography_fips="21111",year="2025",period_start="2025-01-01",
                   period_end="2025-12-31",evidence_type="property",report_type="owner",market_id="ac-nulu-subject",
                   market_name=hotel["listed_name"],source="Local owner filing",room_rate_usd="185.04",occupancy_pct="73.5")
            writeRows(ANNUAL,[r,dict(r,market_id="no-adr",room_rate_usd="",evidence_type="countywide"),
                              dict(r,market_id="half-year",period_start="2025-07-01",evidence_type="countywide"),
                              dict(r,market_id="outside",geography_fips="18000",evidence_type="in_county_sample")])
            writeRows(SOURCE_DATES,[dict(source=r["source"],available_by="2026-02-28")])
            st=dict(state_fips="21",geography="Kentucky",year="2015",brand="",period_start="2015-01-01",period_end="2015-12-31",
                    room_rate_usd="91.19",occupancy_pct="61.5",available_by="2016-11-08",source="Statewide historical survey")
            writeRows(STATE,[st,dict(st,geography="United States",state_fips="00")])
            syncCatalog(d)
            (d/ANNUAL).unlink()
            today=date(2026,11,28)
            def scopes(county="Jefferson",flag=None,site=None,when=today):
                return [r["scope"] for r in kentuckyBenchmarks(d,county,brand=flag,siteId=site,asOf=when)]
            self.assertEqual(scopes(flag="AC Hotels"),["Local same-brand hotel example","Kentucky statewide"])
            self.assertEqual(scopes(site="ac"),["Subject hotel","Kentucky statewide"])
            self.assertEqual(scopes(flag="Fairfield"),["Kentucky statewide"])
            self.assertEqual(scopes(county="Fayette",flag="AC Hotels"),["Kentucky statewide"])
            self.assertEqual(scopes(flag="AC Hotels",when=date(2026,1,1)),["Kentucky statewide"])
            self.assertEqual(scopes(when=date(2016,1,1)),[])
