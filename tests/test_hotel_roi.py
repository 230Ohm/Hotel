import csv
import tempfile
import unittest
from pathlib import Path

from pricing.hotelRoi import calculateRoi, monthlyRevenue
from pricing.localCosts import calculatePropertyTax, franchiseTerms, operatingPermit, readTaxRates


class HotelRoiTests(unittest.TestCase):
    def demo(self, **changes):
        inputs = dict(mode="build", brand="Hampton Inn", rooms=90, year=2026,
                      occupancy=65, adr=140, propertyTax=120000, payroll=750000,
                      admin=95000, marketing=40000, utilities=120000, repairs=60000,
                      allInBudget=14e6, landPrice=1e6, buildingBasis=9e6,
                      ffeBasis=1e6, loanAmount=8e6, loanRate=7.25, holdYears=10)
        return calculateRoi({**inputs, **changes})

    def testBudgetAndOperatingReconciliation(self):
        result = self.demo(withGc=False)
        self.assertEqual(result["totalCost"], 11.2e6)
        self.assertEqual(result["remainingBudget"], 10.2e6)
        self.assertEqual(result["equity"], 3.2e6)
        self.assertAlmostEqual(result["roomRevenue"], 365*90*.65*140)
        self.assertAlmostEqual(result["otherIncome"], result["totalRevenue"]*.0001)
        self.assertAlmostEqual(result["expenses"]["franchise"], result["totalRevenue"]*.15)
        self.assertEqual(result["expenses"]["operatingPermit"],300)
        self.assertAlmostEqual(result["accountingProfit"] - result["cashAfterDebt"],
                               result["reserve"]+result["principal"]-result["depreciation"])
        for cap, exitCase in result["exitValues"].items():
            self.assertAlmostEqual(exitCase["gross"] * cap / 100, result["terminalNoi"])
            self.assertAlmostEqual(exitCase["profit"], result["cashTotal"] + exitCase["net"] - result["equity"])

    def testItemizedInterestContingencyLand(self):
        result = self.demo(allInBudget=None, hardCost=8e6, softCost=1e6, ffe=1e6, permits=50000,
                           averageConstructionDebt=8e6, constructionMonths=12, constructionRate=7.5)
        self.assertEqual(result["costs"]["contingency"], 900000)
        self.assertEqual(result["costs"]["constructionInterest"], 600000)
        self.assertEqual(result["costs"]["initialFranchiseFee"], 100000)
        self.assertEqual(result["totalCost"], 12_650_000)
        self.assertEqual(result["totalCost"]-1e6, result["remainingBudget"])
        fixed = self.demo(openingOffer=15e6)
        self.assertEqual(fixed["openingProfit"],15e6*.98-14e6)

    def testEmptyLegacyAmountsPreserveTheBuildProjection(self):
        expected = self.demo()
        for blank in (None, "", "  ", 0, 0.0, " 0.00 ", "-0.0", "0e2"):
            with self.subTest(blank=blank):
                self.assertEqual(self.demo(purchasePrice=blank, renovation=blank, closingCosts=blank,
                                           extraLand=blank, closureMonths=blank), expected)

    def testHistoricalAcquisitionInputsCannotBecomeConstructionCosts(self):
        for inputs in (dict(mode="buy", purchasePrice="0.00"), dict(mode="other"), dict(purchasePrice=10e6),
                       dict(renovation=500000), dict(extraLand="-10"), dict(closingCosts="0.01"),
                       dict(closureMonths="unknown"), dict(purchasePrice="1e-400")):
            with self.subTest(inputs=inputs), self.assertRaisesRegex(ValueError, "construction project"):
                self.demo(**inputs)

    def testGuestTaxesAreCollectedOutsideOperatingIncome(self):
        base = self.demo()
        withTax = self.demo(localLodgingPct=3,taxableRoomSharePct=80)
        taxable = withTax["roomRevenue"] * .8
        self.assertAlmostEqual(withTax["guestTaxes"]["total"], taxable * (.04 + 1.04*.06))
        self.assertEqual(withTax["cashAfterDebt"], base["cashAfterDebt"])
        self.assertIsNone(base["guestTaxes"])

    def testRevenueTargetAndActualMonthLengths(self):
        target = 366*90*.65*140
        solved = self.demo(year=2024, targetRoomRevenue=target, occupancy=None,
                           yearInputs={2025:{"propertyTax":175000}})
        self.assertAlmostEqual(solved["months"][0]["occupancy"],65)
        self.assertEqual(solved["years"][1]["expenses"]["propertyTax"],175000)
        self.assertAlmostEqual(solved["years"][1]["months"][0]["occupancy"],65)
        inverse = self.demo(year=2024,targetRoomRevenue=target,adr=None)
        self.assertAlmostEqual(inverse["months"][0]["adr"],140)
        with self.assertRaisesRegex(ValueError,"above 100%"):
            self.demo(year=2024,targetRoomRevenue=target*2,occupancy=None)
        schedule = [{"occupancy":0,"adr":150} for _ in range(12)]
        schedule[1]={"occupancy":100,"adr":100}
        self.assertEqual(monthlyRevenue({"monthProjections":schedule},10,2024)[1]["roomRevenue"],29000)

    def testLoanPayoffAndMissingInputs(self):
        result = self.demo(loanYears=1,holdYears=2,loanRate=0)
        self.assertAlmostEqual(result["years"][0]["principal"],8e6)
        self.assertEqual(result["years"][1]["principal"],0)
        self.assertEqual(result["exitDebt"],0)
        self.assertIsNone(self.demo(ffeBasis=None)["accountingProfit"])
        with self.assertRaisesRegex(ValueError,"site costs more"):
            self.demo(landPrice=18e6)
        otherBrand = self.demo(brand="Unresearched")
        self.assertAlmostEqual(otherBrand["expenses"]["franchise"], otherBrand["totalRevenue"] * .15)
        with self.assertRaisesRegex(ValueError,"property tax"):
            self.demo(propertyTax=None)
        self.assertIsNone(self.demo(occupancy=0)["exitValues"][9]["gross"])

    def testTaxAndBrandVerification(self):
        self.assertEqual(operatingPermit(50), 275)
        self.assertEqual(operatingPermit(600), 425)
        self.assertEqual(operatingPermit(601), 450)
        self.assertEqual(operatingPermit(2), 0)
        self.assertEqual(franchiseTerms("Hampton Inn",151)["initial"],100400)
        self.assertEqual(franchiseTerms("Tru by Hilton",90)["initial"],100000)
        self.assertIsNone(franchiseTerms("Indigo",90)["initial"])
        entries = [
            ("state","state","KY",10.6,45),("county","county","Countywide",23.9,27),
            ("123","school","Mayfield Independent",72.1,74),("456","city","Mayfield",21.2,24)
        ]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"Kentucky_property_tax_rates.csv"
            with path.open("w",newline="") as out:
                writer=csv.writer(out)
                writer.writerow(("county","year","id","kind","name","realRate","tangibleRate","source"))
                for row in entries:
                    writer.writerow(("Graves",2025,*row,"test"))
            self.assertEqual(readTaxRates(directory,"Graves",2024),[])
            rows=readTaxRates(directory,"Graves")
            amount=calculatePropertyTax(1e6,100000,rows,200)
            self.assertAlmostEqual(amount,1e6*.01278+100000*.017+200)
            with self.assertRaisesRegex(ValueError,"school"):
                calculatePropertyTax(1e6,0,rows[:2])
            with self.assertRaisesRegex(ValueError,"twice|district"):
                calculatePropertyTax(1e6,0,rows+rows[-1:])

    def testPublishedKentuckyTaxRegistersWhereInstalled(self):
        dataDir = Path.home() / "Downloads" / "Hotel_data"
        book = dataDir / "Kentucky_property_tax_rates.csv"
        if not book.is_file():
            self.skipTest("Kentucky property tax register is not installed.")
        with book.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        for taxYear, stateRate in zip(range(2018, 2026), (12.2,12.2,12.2,11.9,11.5,11.4,10.9,10.6)):
            subset = [r for r in rows if int(r["year"]) == taxYear]
            for kind in ("state","county","school"):
                self.assertEqual(len({r["county"] for r in subset if r["kind"] == kind}),120)
            for state in (r for r in subset if r["kind"] == "state"):
                self.assertEqual(float(state["realRate"]),stateRate)
                self.assertEqual(float(state["tangibleRate"]),45)
        rates = readTaxRates(dataDir,"Graves",2025)
        mayfield = [r for r in rates if r["kind"] in ("county","state")
                    or "mayfield" in r["name"].casefold() and r["kind"] in ("school","city")]
        self.assertAlmostEqual(calculatePropertyTax(1e6,0,mayfield),12780)

