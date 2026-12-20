import { EmptyState, PageTitle } from "@/components/evidence";

export default function Library() {
  return (
    <>
      <PageTitle>Library</PageTitle>
      <EmptyState
        title="No reports yet"
        description="Annual reports will appear here once document import is available."
      />
    </>
  );
}
