"""Gold feature set F2, group 4a: rolling signals, burst measures, behavioural baselines, flow links and paths (D-161).

F2 is additive. It reads the finished F1 tables of one build (and allowed Silver) and writes its own tables beside
them, each row marked `feature_set_version = 'F2'`. It never writes to an F1 table, never changes an F1 column, and an
F1 build never depends on it. Every value for a day uses only what was recorded by the end of that day (D-106).
"""

FEATURE_SET_VERSION = "F2"
DWELL_HOURS = 168  # a payment out is matched to money in at most this many hours older (matching rule FIFO_168H)
MATCHING_RULE = "FIFO_168H"
MIN_PATH_HOPS, MAX_PATH_HOPS = 2, 4  # a path is two to four payments; longer chains are cut at four, and nothing marks the cut
PATHS_PER_START = 50  # work limit: places for one starting payment's paths, by path day and then ids (D-169)
BURST_SHORT, BURST_LONG = 7, 90  # days of the burst ratios
BASELINE_FIRST_END, BASELINE_LAST_END = 31, 150  # baseline windows end 31 to 150 days before the day, 30 days long
BASELINE_WINDOW, BASELINE_STEP = 30, 7  # a 30-day window ends every 7 days
BASELINE_SPAN = BASELINE_LAST_END + BASELINE_WINDOW  # the baseline looks back this many days: 180
MATURE_DAYS, YOUNG_DAYS = 90, 30  # history days before the 30-day window: MATURE >= 90, YOUNG >= 30, else NONE
MAD_SCALE = 1.4826  # makes the median absolute deviation comparable to a standard deviation
ROBUST_CAP = 10.0  # robust_z is cut at plus and minus this
PEER_MIN_MEMBERS = 20  # other customers a peer comparison needs; with fewer the group is widened, or nothing is judged
LARGE_PAYEE_FLOOR_USD = 1000  # a first payment to a payee is large from this amount, or 3 times the account's median
LARGE_PAYEE_MULTIPLE = 3
LATE_AFTER_DAYS = 1  # recorded more than this many days after it happened counts as late
MIN_CASH_DEPOSITS_FOR_GAPS = 4
