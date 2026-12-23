import assert from "node:assert/strict";
import { test } from "node:test";
import { questions, units } from "../lib/filing.ts";

test("suggest only supported metrics in the selected filing and year", () => {
  const data = {
    periods: ["FY2021", "FY2020"],
    margins: {},
    statements: [
      {
        statement: "balance",
        sections: [
          {
            rows: [
              {
                metric: "total_assets",
                cells: [{ verified: true, period: "FY2020" }],
              },
              {
                metric: "total_liabilities",
                cells: [{ verified: false, period: "FY2021" }],
              },
              { metric: null, cells: [{ verified: true, period: "FY2021" }] },
            ],
          },
        ],
      },
    ],
  };
  assert.deepEqual(questions(data), ["What were total assets in FY2020?"]);
  assert.deepEqual(questions({ ...data, statements: [] }), []);
});
test("statement captions follow the actual units", () => {
  assert.equal(
    units([{ fact_type: "monetary", currency: "EUR", scale: 1000 }]),
    "EUR thousands",
  );
  assert.equal(
    units([{ fact_type: "monetary", currency: null, scale: 1 }]),
    "Currency or scale unclear",
  );
});
