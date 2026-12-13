from hypothesis import settings

# Hypothesis keeps failing examples in a local database by default. Generated identity
# numbers and IBANs are valid by construction, so they must never be written to disk.
settings.register_profile("kunye", database=None, deadline=None)
settings.load_profile("kunye")
