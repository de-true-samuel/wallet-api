"""Money is always an integer number of minor units plus an ISO 4217 currency code."""

# currency -> number of minor-unit decimal places (display only; storage is always integers)
CURRENCIES: dict[str, int] = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "CAD": 2,
    "AUD": 2,
    "CHF": 2,
    "NGN": 2,
    "GHS": 2,
    "KES": 2,
    "ZAR": 2,
    "JPY": 0,
}

# Far below BIGINT's 9.22e18 so sums of many entries can never overflow.
MAX_AMOUNT = 10**15
