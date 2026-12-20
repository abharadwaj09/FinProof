import { EmptyState, PageTitle } from "@/components/evidence";

export default function Library() {
  return (
    <>
      <PageTitle>Library</PageTitle>
      <EmptyState
        title="No reports yet"
        description="Choose an annual report to upload when import is available."
      />
    </>
  );
}
