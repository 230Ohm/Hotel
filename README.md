# Kentucky Hotel Price Estimator

## Get a price estimate on Windows

1. Double-click **Hotel Price Estimator.exe**.
2. For an existing hotel, search for its name or street and select it. For a proposed hotel, choose its Kentucky county and enter the number of rooms or floor area if you know them.
3. Click **Estimate sale price**. The result shows a price range for the entire hotel and how many local sales informed it.

The desktop app runs offline. It finds `Hotel_data` beside the app or in Downloads. On another Windows x64 computer, copy the executable and your `Hotel_data` folder together. If you store the data elsewhere, choose that folder when the app asks. Reopen the app after updating your records to use the latest data.

## Running from source

Use Python 3.10 or newer with Tk. Run `python main.py` for the desktop window or `python main.py --menu` for the research menu. The plotting tools in the research menu also use Matplotlib. Both entry points accept `--data-dir "C:\path\to\Hotel_data"`.

The research menu reads the UTF-8 CSVs in the data folder. It keeps the sale inventory and manual entries in `hotels.sqlite3` and the sourced property evidence in `hotel_property_evidence.sqlite3`. The desktop estimator reads the same data using temporary working copies.

- `Kentucky_120_county_comparison.csv` supplies county names and FIPS codes.
- `Kentucky_hotel_directory.csv` supplies hotel sites and alternate names.
- `Kentucky_property_values.csv` supplies transaction and appraisal records. Its 27 screened Fayette sales are already included.

## Research menu

1. **Add a sale.** Select a county, search for a hotel or type `/new`, enter the closing date, whole-hotel price and source, then confirm. Floor area is optional. The app saves new sales in SQLite and the next prediction uses eligible additions. Keep a backup of the database to preserve your entries.
2. **Evaluate model.** Compare the two-stage model, a single regression, and the median price per square foot on 2025 sales. All methods train on earlier sales, with test properties excluded. The report shows each prediction, its actual price and tier, and the mean absolute dollar error.
3. **Compare sale price and build cost by square foot.** Enter the hotel's floor area. Circles show recorded sales, squares show reported completed project costs and triangles show development budgets. The star marks the estimated whole-hotel sale price. Click a point to see its property, source and available financial history in the terminal. The terminal also shows the county construction cost comparisons available for your floor area.
4. **Buy an existing hotel or build new.** Enter one room count or an inclusive range such as `40-100`. **Buy existing** opens first. Select a county, enter the whole-property purchase price, initial renovation budget, buyer closing costs and any months closed at takeover. The maps show the break-even purchase price and the profit from operating and reselling. **Build new** shows the bid needed at opening and the separate build, operate and sell scenario. Open **Sources & financials** for the cost breakdown, annual operating estimates, comparable transactions and actual hotel disclosures.
   **County stats** maps annual occupancy and average daily rate (ADR). Choose a county and year to see the reported market, hotel segment, source and revenue per available room (RevPAR). When several reports exist, browse the individual reports. Maps retain all 120 counties and show missing observations in gray. In the financial views, choose the county's STR market, ending year and length of hold.
5. **Compare calendar years.** Enter a room count or range, then one year or an inclusive year range such as `2016-2025`. Press Enter for the latest year with a matched in-county STR benchmark. For a year range, the terminal shows each year separately and the map has a year slider. Years without a qualifying benchmark stay visible with no estimate. This comparison uses a hypothetical limited-service cost budget and a 9% cap rate on positive modeled operating income.

6. **Look up property evidence.** Search by hotel name or county. Each selection identifies either an individual property or a local hotel market. A property record can include its construction and opening, sale history, financing, earnings, dated bankruptcy filings, room performance and references to hotel reports.
7. **Classify a whole hotel's sale price.** Choose a Kentucky county and search for a hotel, or leave the hotel blank to describe a hypothetical property. Enter the valuation date and any known size, room count or other inputs. The classifier returns Lower, Middle and Upper price bands, a probability for each band, and the facts it could use for your hotel. Choose **D** for training data coverage or **T** for a historical test.

### How the whole-hotel price classifier works

Each training example is a dated, priced whole-property transaction matched to a Kentucky hotel. A sale can qualify with unknown square footage. Known portfolio allocations, uncertain closings and mixed-asset transactions outside the target are excluded. New construction can supply an unsold hotel's characteristics and costs. A sale is required to establish the outcome used for training. The app fits from the current data when you use the classifier.

Price cutoffs divide the training sale prices into three ordered bands near thirds. Dollar amounts are historical nominal USD. A regularized ordinal logistic model learns how the observed inputs relate to crossing each price cutoff. Both boundaries share feature weights. The reported tier minimizes expected distance across the ordered tiers, so it can differ from the single most probable tier. Percentages are model estimates. A missing measurement has its own treatment and a sparsely documented type of evidence can have too few examples to learn from.

The available predictors cover location, valuation year, area, room count, age, an earlier documented sale or appraisal, construction costs, loans, prior owner filings, and hotel or local market room rates, occupancy and earnings. A property and a local market each have their own rate and occupancy fields. Comparable construction figures and market observations are matched inside the property's county. The app describes input coverage for the selected hotel and how many training sales came from the selected county. Realized seller gains, proceeds of the target sale and hypothetical profit estimates remain available in the financial views.

Construction budgets, completed expenditures, eligible costs and hotel components have distinct meanings. For a new reviewed disclosure in `Kentucky_hotel_build_costs.csv`, set `classifier_scope` to `hotel` or `hotel_component` and `classifier_cost_basis` to `budget`, `completed` or `certified`. Link it to a single completed project and site. The classifier can retain the reported hard cost, soft cost and furniture, fixtures and equipment amounts under their own cost basis. A project-wide budget for a multi-use development needs a documented allocation to the specific hotel.

Historical prediction uses already closed sales. A named hotel's own transactions are excluded from the model fit. A previous sale price can still describe that hotel if it was public by the valuation. The classifier uses dated source availability for financial and operating reports and accepts extra source dates in an optional `Kentucky_classifier_source_dates.csv` in the data folder, with columns `source,available_by` (ISO date). A hotel building's physical characteristics recorded for the sale are treated as observable at valuation. A county-recorded sale with no separate publication date can supply a historical training label under the assumption its price was recorded at closing. An unambiguous current directory room count can fill a present-day query.

For testing, **T** with a blank year evaluates the last five completed calendar years. For each year it fits using earlier sales from other properties, derives fresh training cutoffs and scores the later transactions. Enter a single year to see that year's price boundaries and test counts. The square-footage-only ordinal model and the most-common-tier baseline use the same folds and test sales. Accuracy measures exact tier matches. Mean tiers off counts a Lower-to-Upper miss as two.

### Adding property evidence

Edit the following CSVs in the data folder and restart the app. Preserve the headers. Record amounts in their original nominal dollars, include the source and its page or table, and leave undisclosed values blank.

- `Kentucky_build_area_evidence.csv` holds one reviewed amount per project for the chart. Include the total building floor area and what the cost covers. A two-brand building gets one point for the combined project. A documented cost with unknown floor area remains available in the property lookup. Keep itemized hard costs, soft costs, furniture, fixtures and equipment and differently scoped disclosures in `Kentucky_hotel_build_costs.csv`.
- `Kentucky_property_finance_evidence.csv` records the borrower or reporting owner, date, amount and accounting basis. Enter the borrower name and loan purpose in `basis`. A loan commitment, outstanding balance, operating income, seller's gain on sale and total realized owner profit each have a distinct metric. A bankruptcy row names the filing entity and date. Missing filings or investor cash flows stay unknown.
- `Kentucky_monthly_hotel_performance.csv` accepts one calendar month (`YYYY-MM`) per county, scope and stable hotel or market ID. Choose `subject` for the named hotel's own results or `in_county_market` for a documented market wholly within that county. Use the subject or competitive-set row from the report as appropriate. Enter occupancy as a percentage, ADR as average dollars per room sold and reported RevPAR if available. Use `report_type=star` for a named STAR report, `str` for STR data, `owner` for an owner's disclosure or `other` for another source. Enter a source URL or local report reference, the specific table and an optional directory `site_id` for a named hotel. Keep the same ID across months for the same coverage. Trailing-year and year-to-date figures have different periods.
- `Kentucky_hotel_report_sources.csv` records where a hotel's reports are documented, who received them and which exhibits contain figures. A management agreement requiring STAR delivery can be recorded even when the exhibit contains no room statistics.

The graph shows observations in historical nominal dollars. The sale-price regression uses recorded sales with matched floor areas. The terminal build estimate multiplies your floor area by the same county's median completed project cost per square foot in 2024 purchasing power. Only fixed amounts for reviewed, comparable completed projects inside the ten-year study qualify (`benchmark=yes`). One project gives a unit-cost reference. Two or more give a size-adjusted estimate and an extrapolation flag outside the observed area range. Earlier projects, budgets and mixed-use or conflicting area records can still have historical points on the graph. A project-wide figure can include land, parking, restaurants or equipment depending on its source.

### Ten-year study inputs

The history uses the ten complete operating years 2016–2025 and screens documented sales and new-build evidence from November 26, 2016 through November 26, 2026. Each modeled year replays its room rate and occupancy for the hypothetical hotel. A shorter hold uses consecutive calendar years up to the selected ending year. Resale uses county sales from the full study window even when the selected operating period is earlier. The calculation uses constant 2024 dollars and undiscounted, unlevered pre-tax cash flows.

For an existing hotel, profit equals operating income earned during ownership plus 98% of the gross resale price, less the purchase price, initial renovations and buyer closing costs. A blank purchase price uses the operating-sale comparable benchmark. The same benchmark sets the gross resale price, so the default assumes zero appreciation in constant dollars. Renovations and buyer costs default to zero until entered. Renovation closures start in January of the first year and reduce room nights for the closed calendar months. Fixed annual overhead continues. The break-even purchase price is the bid that leaves zero profit under those assumptions. A negative value shows the cash shortfall even if the property transferred for free.

- `Kentucky_county_hotel_performance.csv` contains reviewed in-county hotel statistics. The financial views use eligible STR market evidence from this file for each year of the hold. County stats also shows other local reports and individual hotels with their sources.
- `Kentucky_hotel_build_costs.csv` and `Kentucky_hotel_new_builds.csv` retain the disclosed scopes and original nominal construction amounts. `Kentucky_build_cost_reviews.csv` identifies cases where a size-adjusted cost comparison is possible. The default design uses national limited-service cost allowances, a $1 million land budget and a $300,000 allowance for net post-opening costs through stabilization. Full operating years begin after the modeled stabilization period.
- `Kentucky_sale_financials.csv` augments `Kentucky_property_values.csv` with verified transaction scope, hotel classification and financial disclosures. The operating resale scenario uses inflation-adjusted standalone prices per room for reviewed operating peers. It uses the latest eligible sale per distinct property within the county. A single local sale is shown with a count of one. A county without an eligible sale has no comparable-sale estimate. Sparse pools, service mix and age differences affect the estimate. The county evidence gives individual sales, a price-range sensitivity and an independent 9% income-capitalization check.
- Annual room income deducts $38 per occupied night, $13,000 per room per year in fixed overhead, and a 4% reserve against room revenue. The market study does not contain actual property income statements in every county. Where available, the county evidence shows named hotels' reported results and distinguishes them from this modeled income.

### Using STAR market reports

The relevant benchmark is the market, submarket or competitive set for the proposed hotel's location and service segment. An STR market can span several counties. Only a documented footprint wholly inside the selected county qualifies. For a competitive set, check the set's entire geography. A hotel's address alone only establishes the subject hotel's location. Give each geography, cohort and segment its own stable market ID. Use a new ID for a materially different geographic definition, competitive set or service segment.

The source field distinguishes a publication explicitly identifying a STAR report (`star`) from a table crediting STR with no named product (`str`). The finance view accepts either kind for a verified market. Local tourism reports, appraisals and individual properties can be inspected as separate observations. A model uses one market throughout the selected period. It defaults to a uniquely identified countywide market, or the sole eligible market. Where several candidates remain, use the market control to select the one that fits the hotel.

For each year, occupied room nights equal available room nights multiplied by occupancy. Room revenue equals occupied room nights multiplied by ADR. Occupancy and ADR must come from the same source row. Reported RevPAR takes precedence for display, with a labeled calculation from occupancy and ADR when available. The financial model converts the year's nominal ADR to 2024 dollars before estimating income. A missing operating year prevents a cumulative profit estimate. A missing local sale also prevents a comparable-sale profit estimate.

To extend the data, copy the header from `Kentucky_county_hotel_performance.csv` into an optional `Kentucky_STAR_annual.csv` in your data directory. Add one annual observation per local market, segment and year. Include full January–December dates, the source report or local file reference, the basis for its attribution, the single county FIPS for its footprint, and the evidence establishing that footprint. Record missing figures as empty fields and an actual measured zero as zero. Both files are loaded when the comparison opens. Duplicate entries for a market/year are flagged.

Use the report's annual figures. If building an annual record from monthly reports for the same cohort, add all twelve months of rooms available, rooms sold and room revenue first. Annual occupancy is total rooms sold divided by available rooms, expressed as a percentage. Annual ADR is room revenue divided by rooms sold. RevPAR is room revenue divided by available rooms. Suppressed or missing months leave the year incomplete. [CoStar benchmarking definitions](https://www.costar.com/products/str-benchmark/resources/faqs) · [STR reporting methodology](https://str.com/sites/default/files/covid-faq-12-november-2021.pdf)

## Pooled floor-area sale model (menu options 2 and 3)

A training sale needs a matched hotel, a reported positive sale price and positive floor area at the time of sale. The importer keeps uncertain dates in their original form. Announcement-only periods cannot establish a transaction year for the holdout test.

1. Sort the training prices and use their one-third and two-thirds nearest-rank values as cutoffs for **lower**, **middle**, and **upper** whole-hotel prices. Equal prices stay together. These are price bands for this sample.
2. For each band, compute the mean log floor area. Route a new property to the band whose mean is closest to its log floor area. Actual sale price is needed only for training or scoring.
3. Fit an ordinary least-squares line within each band: the slope is the sum of centered area-price products divided by the sum of squared centered areas. The intercept is mean price minus slope times mean area. A specialist needs three distinct properties and at least two different floor areas. For sparse tiers or sizes outside the selected tier's observed range, use the global line and display the reason.

Option 3 prints the current eligible sale count and the share from Fayette County. Option 2 reports holdout accuracy and errors for the current inputs. A floor-area-only sale estimate depends on the location mix in its training data.

## Project layout

`main.py` handles the menu, `csv_import.py` reads source snapshots, and `storage.py` manages local records. `regression.py` fits a single line. `two_stage.py` handles classification, specialist regressions and holdout evaluation.

Run `python -m unittest discover -s tests -v` from the repository folder.

To rebuild the Windows executable from the source folder with PyInstaller installed, run `python -m PyInstaller --onefile --windowed --name "Hotel Price Estimator" --icon hotel.ico --add-data "hotel.ico:." --add-data "classifierSourceDates.csv:." estimatorWindow.py`. The executable is written to `dist`. The app reads data updates when it opens.
