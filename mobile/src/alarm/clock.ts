/** `HH:MM` of a moment, in the phone's own zone: what the big clock shows. */
export function clockText(moment: Date): string {
  const two = (n: number) => String(n).padStart(2, '0');
  return `${two(moment.getHours())}:${two(moment.getMinutes())}`;
}
