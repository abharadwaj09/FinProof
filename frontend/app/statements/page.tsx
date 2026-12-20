import { EmptyState, PageTitle } from "@/components/evidence";

export default function Statements() {
  return (
    <>
      <PageTitle>Statements</PageTitle>
      <EmptyState
        title="No statements yet"
        description="Financial statements will appear here after a report has been processed."
        showLibrary
      />
    </>
  );
}
