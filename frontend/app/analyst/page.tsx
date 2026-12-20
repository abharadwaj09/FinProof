import { EmptyState, PageTitle } from "@/components/evidence";

export default function Analyst() {
  return (
    <>
      <PageTitle>Analyst</PageTitle>
      <EmptyState
        title="No report selected"
        description="Choose a report in the library to ask questions about its figures."
        showLibrary
      />
    </>
  );
}
