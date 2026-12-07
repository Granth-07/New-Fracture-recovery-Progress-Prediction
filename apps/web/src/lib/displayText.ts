export function displayText(value: string): string {
  return value.replace(/\bsynthetic\b[ \t]*/gi, "").trim();
}
