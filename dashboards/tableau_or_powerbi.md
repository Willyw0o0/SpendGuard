# Executive dashboard in Tableau Public or Power BI

This guide is for you to build one executive dashboard by hand. The data and
SQL are ready. Building it yourself is the point: in an interview you can say
you designed the calculations and layout, and show the public link.

Pick one tool. Tableau Public is free on Mac and Windows and gives you a public
link for your resume. Power BI Desktop is free but Windows only, and its free
tier cannot publish a public link.

## What you are building

One page, read top to bottom in under a minute:

| Area | Visual | Answers |
| --- | --- | --- |
| Top row | 6 KPI tiles: net spend, transactions, fraud rate, fraud amount, open reviews, share decided within 24 hours | How big is the program and is it healthy? |
| Middle left | Line: net spend per day | Is spend steady? |
| Middle right | Horizontal bar: fraud rate by category, sorted | Where is fraud concentrated? |
| Bottom left | Bars plus line: review queue added, resolved, backlog per day | Is the team keeping up? |
| Bottom right | Table: top 10 merchants by fraud amount | Which merchants need attention? |

## The data

Five CSV files in `dashboards/tableau/extract/`, one per query in
[`dashboards/tableau/executive.sql`](tableau/executive.sql). They come from the
warehouse marts as the read only `bi_reader` login, so they hold no PII.

| File | Grain | Used for |
| --- | --- | --- |
| `exec_daily_category.csv` | day x category | KPI tiles, spend trend, fraud by category |
| `exec_merchants.csv` | merchant (all time) | Top merchants table |
| `exec_review_daily.csv` | day | Rule quality (optional fifth tile) |
| `exec_backlog_daily.csv` | day | Review queue chart, open reviews tile |
| `exec_resolution_daily.csv` | queue day | Within 24 hours tile |

The repo has a sample extract from the demo data. To refresh it after a new
demo run:

```bash
make demo              # stack, data, dbt build
make tableau-extract   # rewrites the five CSV files
```

## Option A: Tableau Public

You need: Tableau Public desktop app (free download from
public.tableau.com) and a free Tableau Public profile for publishing.

### 1. Connect the files

1. Open Tableau Public. Under **Connect**, choose **Text file**.
2. Pick `exec_daily_category.csv`. Tableau shows the Data Source page.
3. Check the types in the preview grid. `date_day` must show the calendar icon
   (Date). If it shows Abc, click the icon and choose **Date**. Money and count
   columns must show `#`.
4. Add the other files as **separate data sources**, not joins, because each
   file has its own grain and a join would repeat rows:
   **Data > New Data Source > Text file**, once for each of
   `exec_merchants.csv`, `exec_backlog_daily.csv`, `exec_resolution_daily.csv`.

### 2. Calculated fields

Create each with **Analysis > Create Calculated Field** while the named data
source is selected in the Data pane. Ratios are computed from sums, never by
averaging row ratios, so they stay right at any level of detail.

| Data source | Name | Formula |
| --- | --- | --- |
| exec_daily_category | Fraud Rate | `SUM([Fraud Count]) / SUM([Txn Count])` |
| exec_daily_category | Avg Purchase | `SUM([Gross Spend]) / SUM([Purchase Count])` |
| exec_merchants | Merchant Fraud Rate | `SUM([Fraud Count]) / SUM([Txn Count])` |
| exec_backlog_daily | Open Reviews | `{ FIXED : SUM(IF [Date Day] = { FIXED : MAX([Date Day]) } THEN [Backlog End Of Day] END) }` |
| exec_resolution_daily | Within 24h | `SUM([Reviewed Count] * [Within 24h Share]) / SUM([Reviewed Count])` |

Format: right click each rate field, **Default Properties > Number Format >
Percentage, 1 decimal**. Set money fields to **Currency (Standard)**.

### 3. Sheets

Make one worksheet per visual (the tab at the bottom, **New Worksheet**).

1. **KPI tiles** (6 sheets, one per tile). Drag the measure to **Text** on the
   Marks card, for example `SUM(Net Spend)`. Format it large (Format > Font,
   size 24). Title the sheet with the label, for example "Net spend".
   Measures: `SUM(Net Spend)`, `SUM(Txn Count)`, `Fraud Rate`,
   `SUM(Fraud Amount)`, `Open Reviews` (backlog source),
   `Within 24h` (resolution source).
2. **Net spend per day.** Drag `Date Day` to Columns, right click it, choose
   **Day (exact date)**. Drag `Net Spend` to Rows. Marks type **Line**.
3. **Fraud rate by category.** `Category` to Rows, `Fraud Rate` to Columns.
   Sort descending (toolbar sort button). Drag `Fraud Rate` to **Label**.
4. **Review queue.** `Date Day` (exact date, discrete: right click, Discrete)
   to Columns. Drag **Measure Values** to Rows and keep only `Added` and
   `Resolved` in the Measure Values card. Drag `Backlog End Of Day` to Rows as
   a second axis. Right click the second axis, **Dual Axis**, then set its marks
   to **Line**. Right click the right axis, **Synchronize Axis**.
5. **Top merchants.** `Merchant Name` and `Merchant Category` to Rows. Drag
   `Fraud Amount`, `Txn Count`, `Merchant Fraud Rate` to the view (Tableau
   makes a text table). Sort by `Fraud Amount` descending. Drag
   `Merchant Name` to Filters, choose **Top > By field > Top 10 by Fraud
   Amount Sum**.

### 4. Dashboard

1. **Dashboard > New Dashboard.** Size: **Fixed, 1200 x 900** (Automatic looks
   different on every screen).
2. Drag a **Horizontal** container to the top and drop the 6 KPI sheets in it.
   Hide each sheet title if it repeats the label.
3. Below it, drop the spend line and the fraud by category bar side by side,
   then the review queue chart and the top merchants table.
4. Add a title: "SpendGuard: card spend and fraud, executive view" and a text
   box with the date range and "Synthetic data".

### 5. Publish

1. **File > Save to Tableau Public As**. Sign in with your Tableau Public
   profile. Everything you publish there is public, which is fine here because
   the data is synthetic.
2. Copy the link from your browser and add it to the README and your resume.
3. To update after a new extract: open the workbook, **Data > Refresh All
   Extracts**, then save to Tableau Public again.

## Option B: Power BI Desktop (Windows)

Power BI can query Postgres directly, so you can skip the CSV files.

1. Start the stack: `make up`. Postgres listens on `localhost:5432`.
2. **Home > Get data > PostgreSQL database.** Server `localhost:5432`,
   Database `spendguard_wh`, Data connectivity mode **Import**.
3. Open **Advanced options** and paste one query from
   `dashboards/tableau/executive.sql` (one query per Get data step). Name each
   query after its `-- name:` line in Power Query.
4. Credentials: **Database**, user `bi_reader`, password `BI_READER_PASSWORD`
   from your `.env`. This login is read only and cannot see PII.
5. In **Model view**, leave the tables unrelated (different grains), or add a
   date table and relate `date_day` to it if you want one date slicer.
6. Measures (**Modeling > New measure**, DAX):

   ```
   Fraud Rate = DIVIDE(SUM(exec_daily_category[fraud_count]), SUM(exec_daily_category[txn_count]))
   Net Spend = SUM(exec_daily_category[net_spend])
   Open Reviews = CALCULATE(SUM(exec_backlog_daily[backlog_end_of_day]),
                    exec_backlog_daily[date_day] = MAX(exec_backlog_daily[date_day]))
   Within 24h = DIVIDE(SUMX(exec_resolution_daily,
                    exec_resolution_daily[reviewed_count] * exec_resolution_daily[within_24h_share]),
                    SUM(exec_resolution_daily[reviewed_count]))
   ```

7. Build the same layout with **Card** visuals for the tiles, a **Line chart**,
   a **Clustered bar chart**, a **Line and clustered column chart** for the
   queue, and a **Table** with a Top N filter of 10 on merchant.
8. Save as `.pbix`. Publishing to the web needs a work or school account, so
   for a portfolio take screenshots or export to PDF (**File > Export > PDF**).

## Check your numbers

Your tiles must match the demo data. Compare them with the Excel report
(`make excel-report`, Summary sheet) or run this as bi_reader:

```sql
SELECT sum(net_spend) AS net_spend, sum(txn_count) AS txns,
       round(sum(fraud_count)::numeric / sum(txn_count), 4) AS fraud_rate
FROM marts.mart_spend_by_category;
```

For the committed sample extract: net spend $261,653.26, 2,000 transactions,
fraud rate 2.45%, open reviews 18.
