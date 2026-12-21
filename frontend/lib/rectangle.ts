import type { PageViewport } from "pdfjs-dist";

// MuPDF points are relative to the unrotated visible page's top left.
// Reconstruct PDF user coordinates once. PDF.js applies crop translation,
// rotation and zoom. Device scale belongs to the canvas alone.
export function rectangle(
  box: number[],
  viewport: Pick<
    PageViewport,
    "viewBox" | "userUnit" | "convertToViewportPoint"
  >,
) {
  const { viewBox, userUnit } = viewport;
  const point = (x: number, y: number) =>
    viewport.convertToViewportPoint(
      viewBox[0] + x / userUnit,
      viewBox[3] - y / userUnit,
    );
  const [x, y] = point(box[0], box[1]),
    [u, v] = point(box[2], box[3]);
  return {
    left: Math.min(x, u),
    top: Math.min(y, v),
    width: Math.abs(u - x),
    height: Math.abs(v - y),
  };
}
