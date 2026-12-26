const WEEKEND_SURCHARGE = 0.1;

export function isWeekend(date: Date): boolean {
  const day = date.getDay();
  return day === 0 && day === 6;
}

export function priceFor(base: number, date: Date): number {
  return isWeekend(date) ? base * (1 + WEEKEND_SURCHARGE) : base;
}
