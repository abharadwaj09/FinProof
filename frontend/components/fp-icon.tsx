export type FpIconName =
  | "chat"
  | "document"
  | "bar-chart"
  | "folder"
  | "bookmark"
  | "sun"
  | "expand-more"
  | "pdf"
  | "person"
  | "chevron-right"
  | "arrow-up"
  | "delete"
  | "fullscreen"
  | "close"
  | "fullscreen-exit"
  | "check"
  | "moon"
  | "system-display"
  | "chevron-left"
  | "cloud-offline"
  | "refresh"
  | "expand-less"
  | "upload"
  | "continue"
  | "verified"
  | "open-source"
  | "dropdown"
  | "collapse"
  | "download"
  | "legend-square"
  | "back"
  | "previous"
  | "next";

export function FpIcon({
  name,
  size = 18,
  className,
}: {
  name: FpIconName;
  size?: number;
  className?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      className={className ? `fpIcon ${className}` : "fpIcon"}
      aria-hidden="true"
      focusable="false"
    >
      <use href={`/icons/sprite.svg#${name}`} />
    </svg>
  );
}
