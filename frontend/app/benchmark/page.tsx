import { EmptyState, PageTitle } from "@/components/evidence";

export default function Benchmark() {
  return (
    <>
      <PageTitle>Benchmark</PageTitle>
      <EmptyState
        title="No comparisons yet"
        description="Comparisons need at least two reports with matching periods."
        showLibrary
      />
    </>
  );
}
