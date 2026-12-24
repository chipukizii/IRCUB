/** Validate human-readable text after trimming surrounding whitespace. */
export function textLengthError(value, label, { minimum = 5, maximum = 20, optional = false } = {}) {
  const normalized = value.trim()
  if (optional && !normalized) return ''
  const length = Array.from(normalized).length
  if (length < minimum || length > maximum) {
    return `${label} must be between ${minimum} and ${maximum} characters.`
  }
  return ''
}

/** Validate an optional or required phone number as 10–13 digits. */
export function phoneError(value, optional = false) {
  if (optional && !value.trim()) return ''
  return /^\d{10,13}$/.test(value.trim()) ? '' : 'Phone must contain 10 to 13 digits.'
}

/** Validate an optional or required National ID as 8–10 digits. */
export function nationalIdError(value, optional = false) {
  if (optional && !value.trim()) return ''
  return /^\d{8,10}$/.test(value.trim()) ? '' : 'National ID must contain 8 to 10 digits.'
}

/** Validate a TIN containing 1–10 permitted letters, digits, or separators. */
export function tinError(value) {
  return /^[A-Za-z0-9._-]{1,10}$/.test(value.trim())
    ? ''
    : 'TIN must contain 1 to 10 letters, numbers, periods, underscores, or hyphens.'
}
