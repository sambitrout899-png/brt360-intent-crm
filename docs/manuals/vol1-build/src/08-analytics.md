---
title: Analytics & Reports
---
**Analytics & Reports** (**Workspace → Analytics & Reports**) lets you slice any record down to the last field, chart it your way and see what is coming next.

![Analytics & Reports: Telecom KPIs.](figs/analytics_kpis.jpg)

## Tabs

| Tab | Contents |
|---|---|
| Telecom KPIs | Standard telecom KPIs with **Headlines** (**✨ Explain with AI**), grouped in Revenue & customers (MRR, ARR, ARPU, net adds, service churn, customer churn), Sales (new leads, lead → opportunity, win rate, open pipeline, average deal size, sales cycle), Order fulfilment (backlog, time to activate, fallout, orders), Service assurance (open tickets, MTTR, SLA breaches, repeat faults, CSAT, NPS), Billing & collections (billed, collection rate, DSO, overdue receivables), Network usage (data, voice, SMS, international share, rated usage) and Fraud. Trend charts follow; choose the trend window (6–36 months). **🖨 Print / PDF**. |
| Explore | A drag-and-drop report builder (below). |
| Dashboards | Saved reports arranged as dashboards; **+ New dashboard**, **✨ Telecom starter dashboard**, **✎ Edit layout**. |
| Predictions | Forecasts, churn risk, win chance of open opportunities, customer segments, what customers buy together, unusual usage. |
| Platform health | Service health and performance from monitoring — for administrators of the operator's organization only. |

## Building reports
![Explore: build a report by dropping fields on Rows / columns, Values and Filters.](figs/analytics_explore.jpg)

▸ To build a report in Explore

1. Open **Explore**. Under **Data**, choose the record type (for example *Orders*). Search its fields with **Search n fields…**.
2. Click or drag a field to **Rows / columns** (dimensions; a second one splits the first — a pivot).
3. Drag numbers to **Values** (sum, average, count…); **# Number of records** counts rows. Add custom or calculated measures if needed.
4. Drag any field to **Filters** and set the condition (=, ≠, ≥, <, contains, between…).
5. Choose the chart: Bars, Horizontal, Stacked, 100% stacked, Line, Area, Bar + line, Donut, Pie, Treemap, Heatmap, Scatter, Funnel, Pivot, Table, KPI. Options: Top n (group the rest as Other), Auto sort, data labels.
6. Or type a question and click **✨ Ask** — the report is built for you.
7. Click any bar, slice, point or cell to see the records behind it.
8. Name the report and click **Save as new**. Export with **📄 PDF**, **⬇ Excel** or **CSV**.

> [!NOTE] Large data
> Only the newest 200,000 records are read for a report; add a date filter for the full picture.

▸ To create a dashboard

1. Open **Dashboards**. Click **+ New dashboard** (or create the telecom starter dashboard).
2. Click **✎ Edit layout**, add saved reports, set widths and order (Move left, Move right, Width, Remove).
3. Click **Save layout**. A date filter at the top applies to every tile.

## Predictions
▸ To see churn risk

1. Open **Predictions** and choose the churn view.
2. Filter **High risk / Medium risk / Low risk / Everyone**. Each customer shows churn risk, **Why**, MRR, CLV and tenure. **MRR at risk** sums high and medium risk.

> [!NOTE] Correlation, not cause
> Predictions are learned from your history — a pattern in your data, not necessarily the cause.
