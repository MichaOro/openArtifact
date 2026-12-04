/* The client module of the Notes summary tile: the filters a press applies and the number it shows. */
export default () => ({
  filters: { status: ["done"] },
  value: (summary) => summary.done_24h,
});
