# Review of apple-10k.pdf

[Human review results](../../../docs/extraction.md#apple-human-review-results)
are available for this original sample. Weighted precision was estimated
at 98.98% (50 of 197 reviewed), with 48/50 correct in the sample.
The two revised mappings await independent review.

For a separate review, copy [audit.csv](audit.csv) and edit only human_verdict. Use the original filing to verify the period, caption and row. PDF indexes start at zero.

Seed 202602. Sampled 50 of 197 facts using proportional statement quotas. The sample includes 10 unmapped facts. The raw review score describes this sample, which deliberately oversamples unmapped rows.

| Statement | Population | Sample |
|---|---:|---:|
| income | 57 | 15 |
| balance | 56 | 14 |
| cash_flow | 84 | 21 |

## Automated checks

| Check | Passed | Rate |
|---|---:|---:|
| raw_present | 197/197 | 100.00% |
| bbox_inside | 197/197 | 100.00% |
| value_matches | 197/197 | 100.00% |
| sign_matches | 197/197 | 100.00% |
| scale_matches | 197/197 | 100.00% |
| no_conflict | 197/197 | 100.00% |
| All six | 197/197 | 100.00% |

## Applicable key metrics

| Year | Present | Not applicable | Missing |
|---|---:|---|---|
| FY2024 | 9/9 | equity, total_assets, total_liabilities | — |
| FY2025 | 12/12 | — | — |
| FY2026 | 12/12 | — | — |

## Unmapped labels (11 facts)

- Common stock and additional paid-in capital, $0.00001 par value: 50,400,000 shares authorized; 14,532,259 and 14,773,260 shares issued and outstanding, respectively
- Other

## Review priorities

Ranked by failed checks, then lower confidence and dash notation. A priority row may have passed every automated check.

| PDF index | Section | Row | Metric or label | Period | Raw | Failed checks |
|---:|---|---:|---|---|---:|---:|
| 36 | Shareholders’ equity | 36 | Common stock and additional paid-in capital, $0.00001 par value: 50,400,000 shares authorized; 14,532,259 and 14,773,260 shares issued and outstanding, respectively | FY2026 | 104,815 | 0 |
| 36 | Shareholders’ equity | 36 | Common stock and additional paid-in capital, $0.00001 par value: 50,400,000 shares authorized; 14,532,259 and 14,773,260 shares issued and outstanding, respectively | FY2025 | 93,568 | 0 |
| 38 | operating | 7 | Other | FY2026 | 568 | 0 |
| 38 | operating | 7 | Other | FY2025 | (89) | 0 |
| 38 | operating | 7 | Other | FY2024 | (2,266) | 0 |
| 38 | investing | 22 | Other | FY2026 | (2,389) | 0 |
| 38 | investing | 22 | Other | FY2025 | (1,480) | 0 |
| 38 | investing | 22 | Other | FY2024 | (1,308) | 0 |
| 38 | financing | 32 | Other | FY2026 | (235) | 0 |
| 38 | financing | 32 | Other | FY2025 | (111) | 0 |

## Review sample

The rows follow audit.csv in order. Each crop shows the source cell.

| Crop | PDF index | Statement | Section | Row, col | Label | Metric | Period | Value | Scale |
|---|---:|---|---|---|---|---|---|---:|---:|
| ![01](crops/01.png) | 38 | cash_flow | investing | 21, 7 | Payments for acquisition of property, plant and equipment | capex | FY2024 | -9447 | 1000000 |
| ![02](crops/02.png) | 34 | income | Earnings per share | 24, 2 | Diluted | eps_diluted | FY2026 | 8.98 | 1 |
| ![03](crops/03.png) | 38 | cash_flow | operating | 7, 1 | Other | Unmapped | FY2026 | 568 | 1000000 |
| ![04](crops/04.png) | 38 | cash_flow | financing | 32, 1 | Other | Unmapped | FY2026 | -235 | 1000000 |
| ![05](crops/05.png) | 34 | income | Net sales | 1, 8 | Products | product_revenue | FY2024 | 294866 | 1000000 |
| ![06](crops/06.png) | 34 | income | Operating expenses | 18, 1 | Income before provision for income taxes | pretax_income | FY2026 | 159237 | 1000000 |
| ![07](crops/07.png) | 34 | income | Earnings per share | 23, 2 | Basic | eps_basic | FY2026 | 9.01 | 1 |
| ![08](crops/08.png) | 36 | balance | Shareholders’ equity | 36, 1 | Common stock and additional paid-in capital, $0.00001 par value: 50,400,000 shares authorized; 14,532,259 and 14,773,260 shares issued and outstanding, respectively | Unmapped | FY2026 | 104815 | 1000000 |
| ![09](crops/09.png) | 38 | cash_flow | investing | 22, 7 | Other | Unmapped | FY2024 | -1308 | 1000000 |
| ![10](crops/10.png) | 34 | income | Operating expenses | 18, 7 | Income before provision for income taxes | pretax_income | FY2024 | 123485 | 1000000 |
| ![11](crops/11.png) | 38 | cash_flow | financing | 32, 7 | Other | Unmapped | FY2024 | -361 | 1000000 |
| ![12](crops/12.png) | 38 | cash_flow | financing | 29, 1 | Proceeds from issuance of term debt, net | term_debt_issuance_net | FY2026 | 0 | 1000000 |
| ![13](crops/13.png) | 34 | income | Cost of sales | 7, 1 | Services | service_cost | FY2026 | 29358 | 1000000 |
| ![14](crops/14.png) | 38 | cash_flow | financing | 33, 1 | Cash used in financing activities | financing_cash_flow | FY2026 | -127446 | 1000000 |
| ![15](crops/15.png) | 38 | cash_flow | — | 0, 2 | Cash, cash equivalents, and restricted cash and cash equivalents, beginning balances | beginning_cash_including_restricted | FY2026 | 35934 | 1000000 |
| ![16](crops/16.png) | 34 | income | Earnings per share | 23, 5 | Basic | eps_basic | FY2025 | 7.49 | 1 |
| ![17](crops/17.png) | 36 | balance | Current liabilities | 21, 1 | Other current liabilities | other_current_liabilities | FY2026 | 66124 | 1000000 |
| ![18](crops/18.png) | 36 | balance | Non-current liabilities | 29, 4 | Other non-current liabilities | other_noncurrent_liabilities | FY2025 | 41549 | 1000000 |
| ![19](crops/19.png) | 36 | balance | Current assets | 4, 4 | Accounts receivable, net | receivables | FY2025 | 39777 | 1000000 |
| ![20](crops/20.png) | 36 | balance | Current assets | 3, 1 | Marketable securities | current_securities | FY2026 | 20417 | 1000000 |
| ![21](crops/21.png) | 38 | cash_flow | operating | 15, 7 | Cash generated by operating activities | operating_cash_flow | FY2024 | 118254 | 1000000 |
| ![22](crops/22.png) | 38 | cash_flow | operating | 7, 7 | Other | Unmapped | FY2024 | -2266 | 1000000 |
| ![23](crops/23.png) | 38 | cash_flow | operating | 10, 4 | Vendor non-trade receivables | change_in_vendor_non_trade_receivables | FY2025 | -347 | 1000000 |
| ![24](crops/24.png) | 38 | cash_flow | financing | 28, 1 | Repurchases of common stock | buybacks | FY2026 | -86390 | 1000000 |
| ![25](crops/25.png) | 38 | cash_flow | — | 35, 4 | Increase/(Decrease) in cash, cash equivalents, and restricted cash and cash equivalents | change_in_cash_including_restricted | FY2025 | 5991 | 1000000 |
| ![26](crops/26.png) | 38 | cash_flow | investing | 23, 4 | Cash generated by/(used in) investing activities | investing_cash_flow | FY2025 | 15195 | 1000000 |
| ![27](crops/27.png) | 34 | income | Shares used in computing earnings per share | 28, 4 | Diluted | shares_diluted | FY2025 | 15004697 | 1000 |
| ![28](crops/28.png) | 36 | balance | Current liabilities | 20, 2 | Accounts payable | payables | FY2026 | 82252 | 1000000 |
| ![29](crops/29.png) | 34 | income | Earnings per share | 23, 8 | Basic | eps_basic | FY2024 | 6.11 | 1 |
| ![30](crops/30.png) | 34 | income | Operating expenses | 16, 7 | Operating income | operating_income | FY2024 | 123216 | 1000000 |
| ![31](crops/31.png) | 36 | balance | Current assets | 4, 1 | Accounts receivable, net | receivables | FY2026 | 43817 | 1000000 |
| ![32](crops/32.png) | 38 | cash_flow | operating | 7, 4 | Other | Unmapped | FY2025 | -89 | 1000000 |
| ![33](crops/33.png) | 34 | income | Net sales | 3, 7 | Total net sales | revenue | FY2024 | 391035 | 1000000 |
| ![34](crops/34.png) | 38 | cash_flow | — | 35, 1 | Increase/(Decrease) in cash, cash equivalents, and restricted cash and cash equivalents | change_in_cash_including_restricted | FY2026 | 371 | 1000000 |
| ![35](crops/35.png) | 36 | balance | Non-current assets | 12, 4 | Property, plant and equipment, net | ppe | FY2025 | 49834 | 1000000 |
| ![36](crops/36.png) | 36 | balance | Non-current liabilities | 31, 1 | Total liabilities | total_liabilities | FY2026 | 292455 | 1000000 |
| ![37](crops/37.png) | 34 | income | Operating expenses | 13, 1 | Selling, general and administrative | selling_general_administrative | FY2026 | 29774 | 1000000 |
| ![38](crops/38.png) | 38 | cash_flow | investing | 23, 1 | Cash generated by/(used in) investing activities | investing_cash_flow | FY2026 | -17280 | 1000000 |
| ![39](crops/39.png) | 36 | balance | Non-current assets | 11, 1 | Marketable securities | noncurrent_securities | FY2026 | 80213 | 1000000 |
| ![40](crops/40.png) | 38 | cash_flow | financing | 32, 4 | Other | Unmapped | FY2025 | -111 | 1000000 |
| ![41](crops/41.png) | 36 | balance | Non-current liabilities | 29, 1 | Other non-current liabilities | other_noncurrent_liabilities | FY2026 | 54332 | 1000000 |
| ![42](crops/42.png) | 34 | income | Net sales | 1, 5 | Products | product_revenue | FY2025 | 307003 | 1000000 |
| ![43](crops/43.png) | 38 | cash_flow | investing | 21, 4 | Payments for acquisition of property, plant and equipment | capex | FY2025 | -12715 | 1000000 |
| ![44](crops/44.png) | 34 | income | Operating expenses | 12, 4 | Research and development | research_and_development | FY2025 | 34550 | 1000000 |
| ![45](crops/45.png) | 34 | income | Net sales | 2, 4 | Services | service_revenue | FY2025 | 109158 | 1000000 |
| ![46](crops/46.png) | 36 | balance | Shareholders’ equity | 36, 4 | Common stock and additional paid-in capital, $0.00001 par value: 50,400,000 shares authorized; 14,532,259 and 14,773,260 shares issued and outstanding, respectively | Unmapped | FY2025 | 93568 | 1000000 |
| ![47](crops/47.png) | 38 | cash_flow | investing | 22, 4 | Other | Unmapped | FY2025 | -1480 | 1000000 |
| ![48](crops/48.png) | 36 | balance | Shareholders’ equity | 40, 5 | Total liabilities and shareholders’ equity | liabilities_and_equity | FY2025 | 359241 | 1000000 |
| ![49](crops/49.png) | 36 | balance | Current assets | 8, 4 | Total current assets | current_assets | FY2025 | 147957 | 1000000 |
| ![50](crops/50.png) | 38 | cash_flow | operating | 9, 1 | Accounts receivable, net | change_in_accounts_receivable | FY2026 | -3994 | 1000000 |
