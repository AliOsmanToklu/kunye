"""Künye finds personal data in files, databases and S3 buckets and writes a KVKK inventory.

It runs on the organisation's own machine: nothing it reads leaves the network, and its
reports hold locations, counts and masked samples, never the values themselves.
"""

__version__ = "0.1.0.dev0"
