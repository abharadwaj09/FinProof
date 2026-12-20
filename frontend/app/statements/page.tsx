import { EmptyState, PageTitle } from "@/components/evidence";

export default function Statements() {
  return (
    <>
      <PageTitle>Statements</PageTitle>
      <EmptyState
        title="No statements yet"
        description="Open the library to find a report with financial statements."
        showLibrary
      />
    </>
  );
}
