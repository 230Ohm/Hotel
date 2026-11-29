import unittest
from pricing.hotelRoi import calculateRoi
from pricing.roiViews import roiReport


class FinancingReportTests(unittest.TestCase):
    def project(self, **changes):
        inputs = dict(
            mode="build",
            year=2026,
            rooms=90,
            brand="Hampton Inn",
            allInBudget=14_000_000,
            propertyTax=100_000,
            occupancy=65,
            adr=140,
            operatingExpenseMode="percent",
            treasuryDate="2026-11-27",
            treasuryRate=4.94,
            holdYears=10,
        )
        inputs.update(changes)
        return "\n".join(roiReport(calculateRoi(inputs)))

    def testDefaultsAndRefinanceDollarsAreVisible(self):
        report = self.project()
        for value in (
            "Owner equity (20%)    $2,800,000",
            "Opening loan    $11,200,000",
            "6.94% = 4.94% 10-year Treasury on 2026-11-27 + 2 percentage points",
            "$78,731.10",
            "end of 2032 (year 7)    $9,695,936",
            "Refinance $9,695,936",
            "Recurring franchise fee",
            "15% × ",
        ):
            self.assertIn(value, report)

    def testSaleAtMaturityAndLenderRate(self):
        report = self.project(loanRate=7.25, holdYears=7)
        self.assertIn("7.25% entered for this project", report)
        self.assertIn("balloon paid from sale proceeds", report)
        self.assertNotIn("Refinance $", report)
