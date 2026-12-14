"""Künye finds personal data in files, databases and S3 buckets and writes a KVKK inventory.

It runs on the organisation's own machine: nothing it reads leaves the network, and its
reports hold locations, counts and masked samples, never the values themselves.
"""

__version__ = "0.1.0.dev0"

# __version__ comes first: kunye.models reads it, so importing these before it would be
# circular. ``kunye.scan`` is the function; the module is sys.modules["kunye.scan"].
from kunye.limits import Limits
from kunye.models import ScanReport
from kunye.scan import ScanOptions, scan

__all__ = ["Limits", "ScanOptions", "ScanReport", "__version__", "scan"]
