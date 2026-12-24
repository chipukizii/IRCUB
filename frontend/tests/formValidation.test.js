import assert from 'node:assert/strict'
import test from 'node:test'

import {
  nationalIdError,
  phoneError,
  textLengthError,
  tinError,
} from '../src/formValidation.js'

test('human text accepts trimmed five-to-twenty character values', () => {
  assert.equal(textLengthError(' abcde ', 'Name'), '')
  assert.equal(textLengthError('x'.repeat(20), 'Name'), '')
  assert.notEqual(textLengthError('abcd', 'Name'), '')
  assert.notEqual(textLengthError('x'.repeat(21), 'Name'), '')
})

test('optional human text permits blank values but validates provided values', () => {
  assert.equal(textLengthError('  ', 'Note', { optional: true }), '')
  assert.notEqual(textLengthError('abcd', 'Note', { optional: true }), '')
})

test('phone accepts only ten through thirteen digits after paste', () => {
  assert.equal(phoneError('0712345678'), '')
  assert.equal(phoneError('1'.repeat(13)), '')
  assert.notEqual(phoneError('123456789'), '')
  assert.notEqual(phoneError('1'.repeat(14)), '')
  assert.notEqual(phoneError('+1234567890'), '')
})

test('National ID accepts eight through ten digits', () => {
  assert.equal(nationalIdError('12345678'), '')
  assert.equal(nationalIdError('1234567890'), '')
  assert.notEqual(nationalIdError('1234567'), '')
  assert.notEqual(nationalIdError('12345678901'), '')
  assert.notEqual(nationalIdError('1234-6789'), '')
})

test('TIN accepts one through ten permitted characters', () => {
  assert.equal(tinError('A'), '')
  assert.equal(tinError('TIN-123456'), '')
  assert.notEqual(tinError('TIN-1234567'), '')
  assert.notEqual(tinError('TIN 1'), '')
})
