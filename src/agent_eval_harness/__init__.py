"""Agent Eval Harness: an eval harness for tool-using AI agents.

It runs agents against task suites many times, grades every attempt,
and reports pass rates with confidence intervals, failure types, cost and
latency. A regression gate turns those numbers into a CI pass or fail.
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
