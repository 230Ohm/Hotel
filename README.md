# Hotel
Just comparing data for fun

## Run locally

Use Python 3.10 or newer. From the repository folder run `python main.py`. The app uses only the standard library. To choose a data folder, run `python main.py --data-dir "C:\path\to\Hotel_data"`.

The default folder is `~/Downloads/Hotel_data`. On startup the app reads these UTF-8 CSVs and opens or creates `hotels.sqlite3` alongside them:

- `Kentucky_120_county_comparison.csv` supplies county names and FIPS codes.
- `Kentucky_hotel_directory.csv` supplies hotel sites and alternate names.
- `Kentucky_property_values.csv` supplies transaction and appraisal records. Its 27 screened Fayette sales are already included.

## Menu

1. **Add a sale.** Select a county, search for a hotel or type `/new`, enter the closing date, whole-hotel price and source, then confirm. Floor area is optional. The app saves new sales in SQLite and the next prediction uses eligible additions. Keep a backup of the database to preserve your entries.
2. **Evaluate model.** Compare the two-stage model, a single regression, and the median price per square foot on 2025 sales. All methods train on earlier sales, with test properties excluded. The report shows each prediction, its actual price and tier, and the mean absolute dollar error.
3. **Predict price.** Enter the hotel's floor area in square feet. The app fits on all eligible sales and shows the predicted tier, the regression equation used and the estimated whole-property sale price in nominal dollars.

## Model

A training sale needs a matched hotel, a reported positive sale price and positive floor area at the time of sale. The importer keeps uncertain dates in their original form. Announcement-only periods cannot establish a transaction year for the holdout test.

1. Sort the training prices and use their one-third and two-thirds nearest-rank values as cutoffs for **lower**, **middle**, and **upper** whole-hotel prices. Equal prices stay together. These are price bands for this sample.
2. For each band, compute the mean log floor area. Route a new property to the band whose mean is closest to its log floor area. Actual sale price is needed only for training or scoring.
3. Fit an ordinary least-squares line within each band: the slope is the sum of centered area-price products divided by the sum of squared centered areas. The intercept is mean price minus slope times mean area. A specialist needs three distinct properties and at least two different floor areas. For sparse tiers or sizes outside the selected tier's observed range, use the global line and display the reason.

With the supplied data, 28 sales qualify and 27 are in Fayette County. On the four 2025 holdout sales, the classifier gets one tier right. The two-stage mean absolute error is about $1.89 million, versus $1.33 million for the global line. The model has limited evidence outside Fayette County.

## Project layout

`main.py` handles the menu, `csv_import.py` reads source snapshots, and `storage.py` manages local records. `regression.py` fits a single line. `two_stage.py` handles classification, specialist regressions and holdout evaluation.

Run `python -m unittest discover -s tests -v` from the repository folder.
