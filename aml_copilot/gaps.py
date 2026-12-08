"""The names of what an investigation can fail to check (D-038).

One list of these travels with a run (`missing_sources`), and everything that shows a result obeys it: when it is not
empty, the run is not an all-clear. This module imports nothing, so every layer can use it.
"""

LINKED_SEARCH = "linked-account search"  # failed, stopped at a limit, or never made
FULL_HISTORY = "full transaction history"  # the account's own rows were cut off
TYPOLOGY_ASSESSMENT = "typology assessment"  # it did not run, or what it proposed could not be verified

UNKNOWN_TIER = "unknown"  # a risk tier that cannot be stated because evidence is missing
