#!/usr/bin/env python3
"""D365 Reporting Automation — launcher.  Usage: python d365_report.py --help"""
import sys

from d365_reporting.cli import main

if __name__ == "__main__":
    sys.exit(main())
