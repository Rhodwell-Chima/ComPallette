export function measurement(value: number | null | undefined, digits: number, unit = ''): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? `${value.toFixed(digits)}${unit}` : 'Unavailable';
}
