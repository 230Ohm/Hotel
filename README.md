# Kentucky Hotel Price Estimator

## Get a price estimate on Windows

1. Double-click **Hotel Price Estimator.exe**. The app opens directly to a new hotel construction project. **Example project** fills the form with an editable hypothetical 90-room Hampton.
2. Choose the county, brand, room count, and opening year. The Project tab immediately shows the site price, build budget, and estimated annual property tax. Open **Cost forecast details** for the inputs, source, and evidence supporting the trend. A future format-based build shows a current-year comparison for the same design and acreage when using local parcel evidence.
3. Enter expected occupancy and daily room rate for a return. Under **More project options**, a room-revenue target can solve for either one. A build without a matching in-county parcel uses a clearly labeled estimate from surrounding Kentucky counties when suitable records are available. An exact submarket search keeps its own geography.
4. **Budget & financing** lets you change the hotel format budget, enter an itemized or fixed budget, choose annual expense percentages, or enter a loan. **Calculate return** shows cash flow, book profit, and sale outcomes. The map can compare counties using each county's occupancy and daily rate. Land prices and annual tax bills are optional overrides. In **County map**, the **Current project** view shows each county's land and tax outlook without requiring occupancy or a daily rate. Where the assessment basis is missing, the map shows the county's estimated real estate rate per $100. Save or reopen scenarios from **Results**.

The Windows app runs offline. It looks for `Hotel_data` beside the executable, then in Downloads. To use it on another Windows x64 computer, copy the executable and data folder together. Changes saved through **Hotel records** refresh the desktop estimator. Reopen the app after editing external research CSVs.

## Estimate a purchase price from room revenue

Open **Sale price classifier**, choose the county and brand, and enter the room count. Enter projected occupancy (0–100%) and average daily room rate (ADR), or select **Use Kentucky operating data** to see the available observations and their reporting years. The terminal classifier offers the same choice.

Annual gross room revenue is **rooms × 365 × occupancy ÷ 100 × ADR**. The suggested maximum purchase price is **4 × that revenue**. This owner-selected rule uses gross room sales before expenses, debt payments and reserves. The comparable-sales classifier still produces its own price tier.

For example, select Jefferson County and **AC Hotels**. Apple Hospitality reported 73.5% occupancy and $185.04 ADR for its one Louisville hotel in 2025. Applying those figures to a proposed 90-room hotel gives **$4,467,745** annual room revenue and a **$17,870,978** price guideline. The app calculates the multiple before rounding. The source year, sample and geographic scope travel with the selection.

The operating-data choices require both figures for the same full calendar year and sample. A same-brand example comes from a documented hotel in the selected county. Local market figures can cover several brands. An explicitly labeled historical statewide option uses the 2015 Kentucky STR figures of 61.5% occupancy and $91.19 ADR in 2015 dollars. National franchise disclosures cover a wider geography and do not populate the Kentucky calculation. [Louisville owner results, full-year 2025](https://ir.applehospitalityreit.com/News/news-details/2026/Apple-Hospitality-REIT-Reports-Results-of-Operations-for-Fourth-Quarter-and-Full-Year-2025/default.aspx) · [AHLA/Oxford Economics, Kentucky table, p. 46](https://www.ahla.com/sites/default/files/State_Impact_Data_2016.pdf#page=46)

## Proof of the calculations

### AC Hotel Louisville Downtown — predicted and recorded

The 156-room AC Hotel at 727 East Market Street in Jefferson County was completed in spring 2018 and sold on October 25, 2022. This is a retrospective check. We reconstructed what the app could estimate with information available before construction and before the sale. Amounts are nominal dollars from their respective dates.

| Question | App estimate using earlier information | Recorded outcome | Difference |
|---|---:|---:|---:|
| What would it cost to build? Planning estimate on Jan 29, 2015 | $23,295,000 | $26,000,000 reported by the architect | $2,705,000 low (10.4%) |
| What would it sell for? Floor-area model on Jan 1, 2022 | $6,883,332 | $51,000,000 gross sale price | $44,116,668 low (86.5%) |
| Which sale-price tier? Classifier on Jan 1, 2022 | Upper, above $4,200,000 | Upper at $51,000,000 | Correct tier, with no upper price bound |

**Build estimate.** Louisville Metro's 2014 plan called for about 150 rooms. The historical replay multiplies those 150 rooms by the January 2015 HVS national development benchmark of $155,300 per room, including land. Midscale hotels with food and beverage were used as a proxy for this upscale AC hotel. The estimate has no separate Louisville garage allowance or adjustment for price changes through completion. The architect's $26 million is a reported project cost with no published allocation for land, equipment or parking. The two scopes can differ. Today's desktop construction budget uses a newer survey.

**Resale estimate.** The replay used 156 rooms and a pre-sale report of 67,000 sq ft for the hotel. It held this property out of training. All 23 earlier sales with floor areas used for the dollar estimate were in Fayette County. The tier classifier could use 42 earlier sales, including one in Jefferson County. The sale included a 187-space garage and leased restaurant. The broad tier was right, but the dollar estimate missed most of the price. Subtracting the $26 million project cost from the $51 million sale would omit operating cash flows, financing, additional investment and transaction expenses. Realized owner profit is unknown.

**Reproduce it offline.** With the Kentucky study data loaded, open **Hotel records → Louisville case study**. If the records have not been added to this copy of the study, click **Add example records** once. The report recalculates the estimates and reads the actual amounts and source notes from the local database. From source, run `python -m pricing.caseStudy`, adding `--install-example` on first use. The table uses the November 28, 2026 data snapshot. Adding eligible, dated peer records can change a later replay.

**Documents behind the figures.** The following references are also stored with the case, so a reader can identify the documents offline.

| Evidence | Document and locator |
|---|---|
| Planned rooms and historical budget rate | Louisville Metro Ordinance 132 (2014), Hotel NuLu local participation agreement, Exhibit A, Project Description. HVS *U.S. Hotel Development Cost Survey 2014/15*, Exhibit 2, p. 9. |
| Pre-sale rooms and area | Concord Hospitality, *Innovative Prefabrication of AC Hotel NULU* (2017). Modular Building Institute, *Early Check In With Modular Hotels*, *Modular Advantage*, Q2 2019. |
| Completed project cost | Meyers+Associates, *Hospitality Lookbook* (2024), AC Hotel Louisville project sheet, printed p. 19 (PDF p. 11). The architect gives 93,193 sq ft for its project scope. |
| Closing price, date and assets | Apple Hospitality REIT, FY2022 Form 10-K, Note 2, p. 60, accession 0000950170-23-003449. RobertDouglas, *AC Hotel Louisville Downtown* transaction case study, identifies the garage and leased bar Vetti restaurant. |

### Reproduce a hypothetical 90-room Louisville build

With the `Hotel_data` folder loaded, open **Example project** in a fresh window. On **Project**, choose **Jefferson (Louisville)**, set **Opening year** to **2026**, and enter **100000** for **Annual tax override ($)**. Under **Budget & financing → Loan & sale → Loan overrides and sale assumptions**, enter **6.94** for **Override opening interest rate (%)**. Click **Calculate return**. Fixing the tax and interest rate makes the example repeatable as published rates change.

The example uses a **$14 million** all-in budget, **20%** owner equity, **65%** occupancy and a **$140** average daily room rate. The planned sale is at the end of 2030, after five operating years and before the seven-year balloon. Amounts below are rounded for display.

| What to check in Results | How to get the number | Expected result |
|---|---|---:|
| First-year room revenue | 90 rooms × 365 days × 65% occupied × $140 | $2,989,350 |
| First-year franchise fee | Other income is 0.01% of total revenue, so total revenue is $2,989,350 ÷ 0.9999. The fee is 15% of that total. | $448,447 |
| First-year operating income after reserve | From $2,989,649 total revenue, deduct $1,938,934 operating expenses (including the franchise fee) and $149,482 replacement reserve. | $901,232 |
| First-year cash after loan payments | Borrow $11.2 million at 6.94% over 25 years. The monthly payment is $78,731.10. Deduct 12 payments from operating income after reserve. | −$43,541 |
| Gross resale value | Divide the following year's operating income after reserve ($901,232) by the 9.5% exit cap rate. | $9,486,657 |
| Owner's five-year hold-and-sell profit | Add five years of cash after debt (−$214,960) to the sale price, then deduct selling costs ($189,733), the loan payoff ($10,202,273), and initial equity ($2.8 million). | **−$3,920,310** |

**Why the example loses money.** Even after five years of payments, the loan payoff exceeds the projected sale price. To break even, the owner needs a gross sale price of **$13,486,973**. The calculation is ($2,800,000 initial equity + $10,202,273 remaining debt + $214,960 operating cash shortfall) ÷ 0.98 after selling costs. The app counts the extra operating day in leap year 2028 and rounds after completing the calculation. [Return calculation](pricing/hotelRoi.py) · [Tests for profitable and loss-making builds](tests/test_hold_profit.py)

### How well did the app predict actual sale prices?

On the November 28, 2026 data snapshot, the classifier correctly predicted the **Lower, Middle, or Upper** price tier for **11 of 22 sales (50%)** held out across 2021–2025. Using floor area alone got **7 of 22 (32%)** right. Always choosing the most common training tier got **4 of 22 (18%)** right. Each year's model learned from earlier sales at other hotels.

The 22 sales came from seven counties, with nine in Fayette and five in Warren. This measures historical resale-tier accuracy. Actual development profits and county rankings would need validation against completed projects with known construction costs, operating cash flows, and sale proceeds.

To see the historical test in the app, look under **Statewide sale-price classifier** in **Results** after calculating the example. For the year-by-year breakdown, run `python main.py --menu`, choose **7**, then **T**, and press **Enter** for the latest five complete years. [Historical evaluation code](classifier/classifierModel.py)

## Browse and edit hotel records

1. Open **Hotel records** from the main window. Search by hotel, street or county. The list shows guest rooms and whole-hotel floor area in square feet. When a current or listed figure is missing, a dated measurement can appear with its year and source. A dash means no qualifying figure is on file. To update a hotel's current size, select it, open **Hotel details**, enter either figure and choose **Save hotel details**.
2. Open **Existing records** to see what each source reported about that property. Room counts and floor areas appear beside the date. Some areas cover a combined development, part of a building or a later tax assessment. Select a row and choose **View or edit record** to read its scope or correct a field. **Save correction** preserves the imported value for comparison.
3. For information from a new document, open **Manual entries → New entry**, choose a completed construction cost or a closed sale, and save the event date, amount, scope and document reference. “Final contractor statement, March 2024, page 3” is enough. A hotel can have several sales. To add a property to the directory, choose **New hotel**.

A directory listing, a deed and an appraisal describe different things. One hotel can also have several documents about the same transaction. Edit the row for the document you are correcting. In the Louisville case, the architect's completed project cost and the development register's broader investment figure each have their own entry. The case-study report uses the two documented observations under **Manual entries**.

**Other records** also gives you access to county land prices, tax rates, market occupancy, permit references and other study inputs. You can look up a source there even when it has no confirmed hotel match. County and market figures stay attached to their stated geography.

Select a hotel to see its website audit status beside the room count and floor area. On **Existing records**, search for **Hotel website check** to read the property name, address, dated measurements and source notes offline. A local permit, an operator page and a booking listing are identified separately. Closures, conflicting figures and possible duplicates carry review notes. The **Kentucky hotel verification.xlsx** workbook in `Hotel_data` includes the statewide list and additional listings that still need an identity check.

To correct a website measurement, edit **Rooms** or **Floor area (sq ft)** on the individual website check. The hotel list and profile refresh after you save. The **Dated audit summary** preserves what the audit reported. A sale entered through the research menu can supply a missing floor area, shown with its sale year.

Before the website audit, the November 28, 2026 import contained **15,777 rows from 30 study CSVs**. The directory has **1,242 sites in 106 Kentucky counties**. These counts include source listings and supporting data. They are separate from the number of closed sales eligible for a price prediction.

The active `Hotel_data/hotels.sqlite3` stores the source rows, corrections and manual entries. Saving a correction preserves the imported figure and the original research CSV. Back up the database with the app closed. Close and reopen the app after changing an external research CSV. The model still applies its transaction, date, scope and floor-area rules to eligible evidence.

### Reviewed hotel identities

The November 2026 identity review linked 20 previously unmatched source records to 14 directory sites. Select one, choose **View or edit record → Hotel match evidence**, and read the reasoning and document references offline. The matches identify the property each document concerns. Four Lexington 21c rows belong to one multi-parcel transfer and two Residence Inn Lexington North rows describe the same closing.

One record remains under **Other records**. At 533 Waller Avenue, Fayette County reported day-care and hotel/motel parcels in the same June 2020 transaction. A separate land purchase at 535 Waller in 2021 identifies the later Tru developer. The available documents leave the hotel identity at 533 unresolved.

## Running from source

Use Python 3.10 or newer with Tk. Run `python main.py` for the desktop window or `python main.py --menu` for the research menu. The plotting tools in the research menu also use Matplotlib. Both entry points accept `--data-dir "C:\path\to\Hotel_data"`.

The research menu and desktop use the same hotel catalog in `hotels.sqlite3`. They combine its effective records with the study’s county and market inputs. The research menu rebuilds `hotel_property_evidence.sqlite3` for analysis. The desktop fits models using temporary working copies and saves edits to the active data folder.

- `Kentucky_120_county_comparison.csv` supplies county names and FIPS codes.
- `Kentucky_hotel_directory.csv` supplies hotel sites and alternate names.
- `Kentucky_property_values.csv` supplies transaction and appraisal records. Its 27 screened Fayette sales are already included.

## Research menu

1. **Add a sale.** Select a county, search for a hotel or type `/new`, enter the closing date, whole-hotel price and source, then confirm. Floor area is optional. The app saves new sales in SQLite and the next prediction uses eligible additions. Keep a backup of the database to preserve your entries.
2. **Evaluate model.** Compare the two-stage model, a single regression, and the median price per square foot on 2025 sales. All methods train on earlier sales, with test properties excluded. The report shows each prediction, its actual price and tier, and the mean absolute dollar error.
3. **Compare sale price and build cost by square foot.** Enter the hotel's floor area. Circles show recorded sales, squares show reported completed project costs and triangles show development budgets. The star marks the estimated whole-hotel sale price. Click a point to see its property, source and available financial history in the terminal. The terminal also shows the county construction cost comparisons available for your floor area.
4. **Build a new hotel.** Compare construction costs, operating returns and resale values.
5. **County map.** Inspect land evidence by Kentucky county or metro and compare your calculated projects.
6. **Property evidence.** Look up disclosed construction costs, loans, earnings, bankruptcy filings and the hotel's own operating disclosures.

7. **Estimate the sale-price tier for a proposed hotel.** Choose its Kentucky county. Enter the valuation date and any known size, room count or other inputs. The classifier returns Lower, Middle and Upper price bands, a probability for each band, and the facts it could use for your hotel. Choose **D** for training data coverage or **T** for a historical test.

### How the whole-hotel price classifier works

Each training example is a dated, priced whole-property transaction matched to a Kentucky hotel. A sale can qualify with unknown square footage. Known portfolio allocations, uncertain closings and mixed-asset transactions outside the target are excluded. New construction can supply an unsold hotel's characteristics and costs. A sale is required to establish the outcome used for training. The app fits from the current data when you use the classifier.

Price cutoffs divide the training sale prices into three ordered bands near thirds. Dollar amounts are historical nominal USD. A regularized ordinal logistic model learns how the observed inputs relate to crossing each price cutoff. Both boundaries share feature weights. The reported tier minimizes expected distance across the ordered tiers, so it can differ from the single most probable tier. Percentages are model estimates. A missing measurement has its own treatment and a sparsely documented type of evidence can have too few examples to learn from.

The available predictors include location, year, floor area, rooms, brand, earlier sales or appraisals, construction costs, loans and eligible property financials. A dated source must establish a historical brand. A directory's current name alone cannot establish the brand at sale. The app reports training coverage and optional features with insufficient support.

Construction budgets, completed expenditures, eligible costs and hotel components have distinct meanings. For a new reviewed disclosure in `Kentucky_hotel_build_costs.csv`, set `classifier_scope` to `hotel` or `hotel_component` and `classifier_cost_basis` to `budget`, `completed` or `certified`. Link it to a single completed project and site. The classifier can retain the reported hard cost, soft cost and furniture, fixtures and equipment amounts under their own cost basis. A project-wide budget for a multi-use development needs a documented allocation to the specific hotel.

Historical prediction uses already closed sales. Historical tests exclude the held-out hotel's own transactions from the model fit. Previous sale prices can describe training properties when already public at valuation. The classifier uses dated source availability for financial and operating reports and accepts extra source dates in an optional `Kentucky_classifier_source_dates.csv` in the data folder, with columns `source,available_by` (ISO date). A hotel building's physical characteristics recorded for the sale are treated as observable at valuation. A county-recorded sale with no separate publication date can supply a historical training label under the assumption its price was recorded at closing.

For testing, **T** with a blank year evaluates the last five completed calendar years. For each year it fits using earlier sales from other properties, derives fresh training cutoffs and scores the later transactions. Enter a single year to see that year's price boundaries and test counts. The square-footage-only ordinal model and the most-common-tier baseline use the same folds and test sales. Accuracy measures exact tier matches. Mean tiers off counts a Lower-to-Upper miss as two.

### Adding property evidence

Edit the following CSVs in the data folder and restart the app. Preserve the headers. Record amounts in their original nominal dollars, include the source and its page or table, and leave undisclosed values blank.

- `Kentucky_build_area_evidence.csv` holds one reviewed amount per project for the chart. Include the total building floor area and what the cost covers. A two-brand building gets one point for the combined project. A documented cost with unknown floor area remains available in the property lookup. Keep itemized hard costs, soft costs, furniture, fixtures and equipment and differently scoped disclosures in `Kentucky_hotel_build_costs.csv`.
- `Kentucky_property_finance_evidence.csv` records the borrower or reporting owner, date, amount and accounting basis. Enter the borrower name and loan purpose in `basis`. A loan commitment, outstanding balance, operating income, seller's gain on sale and total realized owner profit each have a distinct metric. A bankruptcy row names the filing entity and date. Missing filings or investor cash flows stay unknown.
- `Kentucky_monthly_hotel_performance.csv` supports independently documented monthly results from an individual owner. Use `scope=subject` and `report_type=owner`, include the hotel, stable identifier, source and table, and retain missing fields as blanks.

The graph shows observations in historical nominal dollars. The sale-price regression uses recorded sales with matched floor areas. The terminal build estimate multiplies your floor area by the same county's median completed project cost per square foot in 2024 purchasing power. Only fixed amounts for reviewed, comparable completed projects inside the ten-year study qualify (`benchmark=yes`). One project gives a unit-cost reference. Two or more give a size-adjusted estimate and an extrapolation flag outside the observed area range. Earlier projects, budgets and mixed-use or conflicting area records can still have historical points on the graph. A project-wide figure can include land, parking, restaurants or equipment depending on its source.

### Land, hotel sales and local costs

- Add sourced parcel sales and asking prices to `Kentucky_land_prices.csv`. Record the county, market, address, acres, date, price, transaction or listing ID, source, zoning and hotel-use evidence. The estimator first looks for similar hotel sites. It can also use verified vacant commercial development land, with hotel approval marked unverified. Qualifying sales range from half to twice the requested acreage. Offered parcels must meet the full acreage requirement and be at most twice that size.
- Two or more documented hotel development purchases set the site allowance at their median price per acre times the proposed acreage. A single documented purchase remains a reference when qualifying hotel-site offers exist. In markets with no documented project purchases, three or more comparable zoning-compatible sales can set the allowance. With sparse sales, qualifying local hotel-site offers supply the median **whole-lot asking price**. The app shows the asking range and retains smaller recorded sales as individual references. An even number of offers yields a midpoint that may differ from every individual asking price. The project can also use a specified local parcel or owner quote.
- If there is no qualifying local evidence, the calculator checks successive rings of Kentucky counties sharing a border. Each donor county contributes one local allowance to the arithmetic mean. Sales and asking prices are averaged separately, using the better represented type at the first qualifying distance, with sales winning ties. A single direct neighbor can be supplemented from the next ring. The parcel view lists the exact donors, crossing counts, dates and sources. Tax rates, hotel operating figures and hotel sale comparisons continue to use the selected county. [Census county adjacency file](https://www.census.gov/geographies/reference-files/time-series/geo/county-adjacency.html)
- All nine metro summaries use the Kentucky member counties identified in `Kentucky_land_geography.csv`. They use direct parcels first and label any surrounding-county estimate. Set the year on the Project tab to view a metro's future land allowance. The included two-acre land table covers all 120 counties and the nine metros.
- Opening-year land projections fit a robust log-linear regression to annual median prices per acre when there are at least five qualifying sales across four years, recent evidence, and sufficient history for the horizon. For a surrounding-county estimate, each donor needs its own qualifying history for a price trend. Asking prices and sparse sale references carry forward at face value. The forecast details show the basis and historical forward errors when available.
- The quick construction budget scales national hotel-format cost components by room count. Building and site work start in 2025 dollars. The app uses observed regional price changes through the latest available year and robust regression thereafter, using up to ten comparable annual observations. Other components keep their survey amounts. Itemized budgets can use current hard and site-work costs or quotes already priced for opening. Fixed all-in budgets keep their entered amount. The construction index data lives in `Kentucky_construction_price_index.csv`. [HVS development budgets, Exhibits 5–6](https://www.hvs.com/article/10509/hvs-us-hotel-development-cost-survey-2026) · [BLS regional construction price index](https://fred.stlouisfed.org/series/PCU2365002365002)
- Annual property tax uses Kentucky state, county and county school district rates applied to estimated real estate and taxable equipment. The details show the rates and assessment assumptions. Future local rates use regression when it improves historical predictions, otherwise the latest published rate carries forward. The hold-period calculation keeps the estimated assessment constant. Use **Tax districts and assessments** for a specific school, city, special district or flat charge, or override with the parcel bill. Guest lodging and sales taxes are recorded separately. [Kentucky Department of Revenue rate books](https://revenue.ky.gov/News/Publications/Pages/Property-tax-rate-books.aspx)

- `Kentucky_permit_jurisdictions.csv` maps the 120 counties to the state’s published local and state inspection contacts. **Permit and project cost sources** opens these references and the local project-cost disclosures. Enter your site-specific permit quote in the itemized budget.

### Reading the return

A fixed all-in budget absorbs the parcel cost. The remaining budget shows what is available for everything else. Itemized construction includes land, site work, hard and soft costs, equipment, permits, startup, franchise fees, financing, taxes and contingency. Owner-builder mode applies a 20% saving to the total GC scenario.

The default operating budget uses shares of total sales from the illustrative 90-room hotel. Operations, including payroll and room supplies, starts at 26.5%, administration at 3.7%, local sales and marketing at 2%, utilities at 3.8%, and repairs and maintenance at 2.5%. These editable rates apply to each year's revenue. Existing saved dollar budgets reopen in annual-dollar mode.

For a branded hotel, the recurring franchise allowance starts at 15% of total hotel revenue. A hotel earning $3,000,000 a year budgets $450,000 for the franchise. Guest taxes collected for the government are excluded. Independent hotels start at zero. Use the agreement rate if you know it. The new franchise application fee is a separate upfront cost.

**Budget & financing → Loan & sale** starts with 20% owner equity. On a $14 million project the owner contributes $2.8 million and borrows $11.2 million. Changing the project budget recalculates both amounts. Change the equity percentage or enter your actual loan, such as `10.6m`. An explicit loan amount takes priority. Enter zero for a project funded entirely with owner equity.

The default annual rate is the dated 10-year U.S. Treasury yield plus two percentage points. The app checks the U.S. Treasury when it opens and every 24 hours while it stays open. You can use the calculator with the most recent saved observation while the check runs or if the connection fails. **Loan & sale** shows the observation date and lets you refresh manually. Opening a saved project keeps its dated benchmark. An entered lender rate takes priority. Opening years in the future use a current planning rate. [U.S. Treasury daily rates](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value=2026)

Payments are spread over 25 years by default. A seven-year balloon means the remaining balance comes due after the seventh year. You can choose a maturity from five to ten years. A sale before or at maturity pays off the outstanding loan. For longer holds, the projection assumes a refinance of the outstanding balance at each maturity, using the opening rate or your replacement rate, with the original payoff date, zero refinancing fees and zero cash-out.

Owner-projected room revenue equals rooms available × days open × occupancy × average daily rate. The calculator subtracts operating expenses, the replacement reserve and loan payments to obtain pre-tax cash flow. Cash-on-cash return divides that annual cash flow by initial equity. Book profit subtracts interest and depreciation from operating income before reserves. Land is excluded from depreciation.

Exit value uses the following year's projected operating income after reserves divided by the chosen cap rate. Net proceeds deduct selling costs and the outstanding loan. Hold-and-sell profit adds cash received during ownership and net sale proceeds, then deducts initial equity. The result shows separate equations for pre-tax accounting profit and cash after debt payments. Amounts are nominal, pre-tax and undiscounted. The Results tab reconciles sale expenses, remaining loan payoff, cumulative operating cash after debt service and initial equity. It also shows the minimum gross resale price needed to break even. The stabilized cap-based exit estimate requires positive operating income after reserves in the year following the sale.

## Pooled floor-area sale model (menu options 2 and 3)

A training sale needs a matched hotel, a reported positive sale price and positive floor area at the time of sale. The importer keeps uncertain dates in their original form. Announcement-only periods cannot establish a transaction year for the holdout test.

1. Sort the training prices and use their one-third and two-thirds nearest-rank values as cutoffs for **lower**, **middle**, and **upper** whole-hotel prices. Equal prices stay together. These are price bands for this sample.
2. For each band, compute the mean log floor area. Route a new property to the band whose mean is closest to its log floor area. Actual sale price is needed only for training or scoring.
3. Fit an ordinary least-squares line within each band: the slope is the sum of centered area-price products divided by the sum of squared centered areas. The intercept is mean price minus slope times mean area. A specialist needs three distinct properties and at least two different floor areas. For sparse tiers or sizes outside the selected tier's observed range, use the global line and display the reason.

Option 3 prints the current eligible sale count and the share from Fayette County. Option 2 reports holdout accuracy and errors for the current inputs. A floor-area-only sale estimate depends on the location mix in its training data.

## Project layout

`main.py` handles the menu, `csv_import.py` reads source snapshots, and `storage.py` manages local records. `regression.py` fits a single line. `two_stage.py` handles classification, specialist regressions and holdout evaluation.

Run `python -m unittest discover -s tests -v` from the repository folder.

To rebuild the Windows executable from the source folder with PyInstaller installed, run `python -m PyInstaller --onefile --windowed --name "Hotel Price Estimator" --icon hotel.ico --add-data "hotel.ico:." --add-data "classifierSourceDates.csv:." --add-data "kentuckyCounties.json:." --add-data "treasury10Year.csv:." --add-data "hotelIdentityReviews.json:." --paths . pricing/estimatorWindow.py`. The executable is written to `dist`. The app reads data updates when it opens.
