"""Scoring the detection engine against the answer key, after findings are saved (D-123).

Only this package reads the answer key, and nothing in detection imports it. It reports totals, never
ids. Synthetic data scored this way says nothing about how a real bank would do.
"""
