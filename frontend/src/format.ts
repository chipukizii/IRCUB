/** Format a backend amount without combining values from different currencies. */
export function money(value: string | number, currency = 'KES'): string {
  const amount = Number(value)
  const formatted = Number.isFinite(amount)
    ? amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : String(value)
  return `${formatted} ${currency}`
}

const paymentChannelNames: Record<string, string> = {
  BANK: 'Bank',
  MOBILE_MONEY: 'Mobile money / M-Pesa (simulated)',
  CASH: 'Cash',
}

export function paymentChannelLabel(channel: string): string {
  return paymentChannelNames[channel] ?? channel.replaceAll('_', ' ')
}
