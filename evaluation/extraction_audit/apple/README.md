# Apple filing review

Human precision is **pending reviewer**. [Download the audit CSV](audit.csv) and fill only the final column. See the [review instructions](../../../docs/extraction.md). The [filing](../../../datasets/reports/apple-10k.pdf) supplies the full header, caption and row context.

## Automated checks

| Check | Passed | Rate |
|---|---:|---:|
| raw_present | 197/197 | 100.00% |
| bbox_inside | 197/197 | 100.00% |
| value_matches | 197/197 | 100.00% |
| sign_matches | 197/197 | 100.00% |
| scale_matches | 197/197 | 100.00% |
| no_conflict | 184/197 | 93.40% |
| all six | 184/197 | 93.40% |

## Ten highest-priority facts

Each triggered the duplicate check. Values appear as printed, in millions. Ties follow PDF order.

| PDF index | Printed page | Row | Label | Period | Raw |
|---:|---:|---:|---|---|---:|
| 36 | 34 | 5 | Vendor non-trade receivables | FY2026 | 39,896 |
| 36 | 34 | 5 | Vendor non-trade receivables | FY2025 | 33,180 |
| 38 | 36 | 7 | Other | FY2026 | 568 |
| 38 | 36 | 7 | Other | FY2025 | (89) |
| 38 | 36 | 7 | Other | FY2024 | (2,266) |
| 38 | 36 | 10 | Vendor non-trade receivables | FY2026 | (6,716) |
| 38 | 36 | 10 | Vendor non-trade receivables | FY2025 | (347) |
| 38 | 36 | 22 | Other | FY2026 | (2,389) |
| 38 | 36 | 22 | Other | FY2025 | (1,480) |
| 38 | 36 | 22 | Other | FY2024 | (1,308) |

## Unmapped row labels

- Accounts payable
- Accounts receivable, net
- Accumulated other comprehensive loss
- Cash, cash equivalents, and restricted cash and cash equivalents, beginning balances
- Cash, cash equivalents, and restricted cash and cash equivalents, ending balances
- Commercial paper
- Common stock and additional paid-in capital, $0.00001 par value: 50,400,000 shares authorized; 14,532,259 and 14,773,260 shares issued and outstanding, respectively
- Deferred revenue
- Increase/(Decrease) in cash, cash equivalents, and restricted cash and cash equivalents
- Intangible assets, net
- Inventories
- Other
- Other current and non-current assets
- Other current and non-current liabilities
- Other current assets
- Other current liabilities
- Other non-current assets
- Other non-current liabilities
- Payments for taxes related to net share settlement of equity awards
- Proceeds from issuance of term debt, net
- Proceeds from maturities of marketable securities
- Proceeds from sales of marketable securities
- Proceeds from/(Repayments of) commercial paper, net
- Purchases of marketable securities
- Repayments of term debt
- Vendor non-trade receivables

## Review sample

Match these rows to audit.csv in order. Use the original PDF to verify the label, fiscal period and units.

| Crop | PDF index | Row, col | Label | Metric | Period | Value | Scale |
|---|---:|---|---|---|---|---:|---:|
| ![01](crops/01.png) | 38 | 5, 7 | Depreciation and amortization | depreciation | FY2024 | 11445 | 1000000 |
| ![02](crops/02.png) | 36 | 21, 4 | Other current liabilities |  | FY2025 | 66387 | 1000000 |
| ![03](crops/03.png) | 34 | 1, 2 | Products | product_revenue | FY2026 | 355533 | 1000000 |
| ![04](crops/04.png) | 34 | 28, 1 | Diluted | shares_diluted | FY2026 | 14720306 | 1000 |
| ![05](crops/05.png) | 34 | 16, 7 | Operating income | operating_income | FY2024 | 123216 | 1000000 |
| ![06](crops/06.png) | 38 | 30, 4 | Repayments of term debt |  | FY2025 | -10932 | 1000000 |
| ![07](crops/07.png) | 38 | 26, 4 | Payments for taxes related to net share settlement of equity awards |  | FY2025 | -5960 | 1000000 |
| ![08](crops/08.png) | 36 | 20, 5 | Accounts payable | payables | FY2025 | 69860 | 1000000 |
| ![09](crops/09.png) | 36 | 14, 1 | Other non-current assets |  | FY2026 | 78116 | 1000000 |
| ![10](crops/10.png) | 36 | 7, 1 | Other current assets |  | FY2026 | 18881 | 1000000 |
| ![11](crops/11.png) | 34 | 17, 7 | Other income/(expense), net | other_income | FY2024 | 269 | 1000000 |
| ![12](crops/12.png) | 38 | 29, 7 | Proceeds from issuance of term debt, net |  | FY2024 | 0 | 1000000 |
| ![13](crops/13.png) | 36 | 24, 4 | Term debt | current_debt | FY2025 | 12350 | 1000000 |
| ![14](crops/14.png) | 38 | 36, 2 | Cash, cash equivalents, and restricted cash and cash equivalents, ending balances |  | FY2026 | 36305 | 1000000 |
| ![15](crops/15.png) | 36 | 40, 2 | Total liabilities and shareholders’ equity | liabilities_and_equity | FY2026 | 404548 | 1000000 |
| ![16](crops/16.png) | 38 | 33, 4 | Cash used in financing activities | financing_cash_flow | FY2025 | -120686 | 1000000 |
| ![17](crops/17.png) | 36 | 15, 1 | Total non-current assets | noncurrent_assets | FY2026 | 230691 | 1000000 |
| ![18](crops/18.png) | 38 | 28, 1 | Repurchases of common stock | buybacks | FY2026 | -86390 | 1000000 |
| ![19](crops/19.png) | 36 | 7, 4 | Other current assets |  | FY2025 | 14585 | 1000000 |
| ![20](crops/20.png) | 36 | 23, 4 | Commercial paper |  | FY2025 | 7979 | 1000000 |
| ![21](crops/21.png) | 38 | 13, 7 | Accounts payable |  | FY2024 | 6020 | 1000000 |
| ![22](crops/22.png) | 34 | 27, 7 | Basic | shares_basic | FY2024 | 15343783 | 1000 |
| ![23](crops/23.png) | 38 | 19, 1 | Proceeds from maturities of marketable securities |  | FY2026 | 34815 | 1000000 |
| ![24](crops/24.png) | 38 | 27, 1 | Payments for dividends and dividend equivalents | dividends | FY2026 | -15721 | 1000000 |
| ![25](crops/25.png) | 34 | 2, 7 | Services | service_revenue | FY2024 | 96169 | 1000000 |
| ![26](crops/26.png) | 36 | 30, 1 | Total non-current liabilities | noncurrent_liabilities | FY2026 | 122540 | 1000000 |
| ![27](crops/27.png) | 38 | 19, 4 | Proceeds from maturities of marketable securities |  | FY2025 | 40907 | 1000000 |
| ![28](crops/28.png) | 34 | 24, 8 | Diluted | eps_diluted | FY2024 | 6.08 | 1 |
| ![29](crops/29.png) | 38 | 14, 7 | Other current and non-current liabilities |  | FY2024 | 15552 | 1000000 |
| ![30](crops/30.png) | 36 | 22, 4 | Deferred revenue |  | FY2025 | 9055 | 1000000 |
| ![31](crops/31.png) | 34 | 6, 1 | Products | product_cost | FY2026 | 215874 | 1000000 |
| ![32](crops/32.png) | 34 | 9, 4 | Gross margin | gross_profit | FY2025 | 195201 | 1000000 |
| ![33](crops/33.png) | 38 | 9, 7 | Accounts receivable, net |  | FY2024 | -3788 | 1000000 |
| ![34](crops/34.png) | 38 | 32, 4 | Other |  | FY2025 | -111 | 1000000 |
| ![35](crops/35.png) | 38 | 9, 1 | Accounts receivable, net |  | FY2026 | -3994 | 1000000 |
| ![36](crops/36.png) | 34 | 3, 1 | Total net sales | revenue | FY2026 | 478834 | 1000000 |
| ![37](crops/37.png) | 38 | 19, 7 | Proceeds from maturities of marketable securities |  | FY2024 | 51211 | 1000000 |
| ![38](crops/38.png) | 38 | 0, 2 | Cash, cash equivalents, and restricted cash and cash equivalents, beginning balances |  | FY2026 | 35934 | 1000000 |
| ![39](crops/39.png) | 34 | 8, 7 | Total cost of sales | cost_of_revenue | FY2024 | 210352 | 1000000 |
| ![40](crops/40.png) | 36 | 11, 1 | Marketable securities | noncurrent_securities | FY2026 | 80213 | 1000000 |
| ![41](crops/41.png) | 34 | 12, 7 | Research and development | research_and_development | FY2024 | 31370 | 1000000 |
| ![42](crops/42.png) | 34 | 27, 4 | Basic | shares_basic | FY2025 | 14948500 | 1000 |
| ![43](crops/43.png) | 34 | 3, 7 | Total net sales | revenue | FY2024 | 391035 | 1000000 |
| ![44](crops/44.png) | 36 | 37, 4 | Retained earnings/(Accumulated deficit) | retained_earnings | FY2025 | -14264 | 1000000 |
| ![45](crops/45.png) | 36 | 40, 5 | Total liabilities and shareholders’ equity | liabilities_and_equity | FY2025 | 359241 | 1000000 |
| ![46](crops/46.png) | 36 | 2, 2 | Cash and cash equivalents | cash | FY2026 | 36305 | 1000000 |
| ![47](crops/47.png) | 38 | 3, 1 | Net income | net_income | FY2026 | 132175 | 1000000 |
| ![48](crops/48.png) | 38 | 31, 7 | Proceeds from/(Repayments of) commercial paper, net |  | FY2024 | 3960 | 1000000 |
| ![49](crops/49.png) | 36 | 39, 4 | Total shareholders’ equity | equity | FY2025 | 73733 | 1000000 |
| ![50](crops/50.png) | 38 | 13, 1 | Accounts payable |  | FY2026 | 12171 | 1000000 |
