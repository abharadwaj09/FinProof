import { EmptyState, PageTitle } from "@/components/evidence";

export default function Benchmark() {
  return (
    <>
      <PageTitle>Benchmark</PageTitle>
      <EmptyState
        title="No comparisons yet"
        description="Find two reports with matching periods to compare their figures."
        showLibrary
      />
    </>
  );
}
