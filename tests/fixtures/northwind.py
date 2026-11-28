"""Loaders for the synthetic Northwind Travel fixtures (a fictional company; every number is made up).

paid_media(): monthly platform data for 6 channels, Jan to Nov 2026, USD.
    {"months": ["2026-01", ...], "channels": {name: {month: {cost, impressions, clicks, reach, conversions, revenue}}}}
mmm_results(): weekly marketing mix model output, 99 weeks (2025|01 to 2026|47), same keys across all channels.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PAID_MEDIA = os.path.join(HERE, "northwind_paid_media.json")
MMM_RESULTS = os.path.join(HERE, "northwind_mmm_results.json")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def paid_media():
    return _load(PAID_MEDIA)


def mmm_results():
    return _load(MMM_RESULTS)
