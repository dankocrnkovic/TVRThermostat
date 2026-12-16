"""Windows stand-in for fcntl, only so Home Assistant's test harness imports.

Home Assistant uses fcntl.flock for its single-instance lock, which tests never take.
"""
LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8


def flock(fd, operation):
    return None
