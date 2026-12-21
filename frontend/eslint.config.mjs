import next from "eslint-config-next/core-web-vitals";
export default [
  ...next,
  {
    files: [
      "app/statements/**/*.{ts,tsx}",
      "components/statements/**/*.{ts,tsx}",
      "lib/statements*.ts",
    ],
    rules: {
      "no-restricted-syntax": [
        "error",
        ...["+", "-", "*", "/", "%", "**"].map((op) => ({
          selector: 'BinaryExpression[operator="' + op + '"]',
          message: "Use backend programs for financial calculations.",
        })),
        {
          selector: "AssignmentExpression:not([operator='='])",
          message: "No client-side totals.",
        },
        {
          selector:
            "CallExpression[callee.property.name=/^(sum|reduce|plus|minus|times|div|mul|add|subtract|multiply|divide)$/]",
          message: "Use verified calculation results.",
        },
      ],
    },
  },
];
