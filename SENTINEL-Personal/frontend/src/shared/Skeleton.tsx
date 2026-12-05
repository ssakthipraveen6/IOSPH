export function Skeleton({
  width = "100%",
  height = 16,
  radius = 4,
}: {
  width?: number | string;
  height?: number | string;
  radius?: number;
}) {
  return (
    <span
      className="sentinel-skeleton"
      data-skeleton=""
      aria-hidden="true"
      style={{ display: "inline-block", width, height, borderRadius: radius }}
    />
  );
}
