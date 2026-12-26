/** Download sizes as the row and its button show them. */
export function megabytes(bytes: number): string {
  return `${Math.max(1, Math.round(bytes / 1e6))} MB`
}

export function progressText(done: number, total: number): string {
  return `${Math.round(done / 1e6)} of ${megabytes(total)}`
}
