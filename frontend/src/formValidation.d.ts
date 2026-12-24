export type TextLengthOptions = {
  minimum?: number
  maximum?: number
  optional?: boolean
}

export declare function textLengthError(
  value: string,
  label: string,
  options?: TextLengthOptions,
): string

export declare function phoneError(value: string, optional?: boolean): string
export declare function nationalIdError(value: string, optional?: boolean): string
export declare function tinError(value: string): string
