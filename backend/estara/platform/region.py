"""The five countries ESTARA V1 is prepared for, and the one the current request belongs to."""
from __future__ import annotations

from contextvars import ContextVar

REGION: ContextVar[str] = ContextVar("region", default="IN")  # how to read a phone number written without its country code
COUNTRIES = {"IN": ("India", "Asia/Kolkata", "INR"), "US": ("United States", "America/New_York", "USD"), "AE": ("United Arab Emirates", "Asia/Dubai", "AED"),
             "GB": ("United Kingdom", "Europe/London", "GBP"), "AU": ("Australia", "Australia/Sydney", "AUD")}
