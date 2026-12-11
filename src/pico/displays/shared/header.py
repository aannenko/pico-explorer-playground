import time


# Three characters per name, sliced out rather than kept as 19 short literals that would each take a qstr slot.
WEEKDAY_NAMES = "MonTueWedThuFriSatSun"
MONTH_NAMES = "JanFebMarAprMayJunJulAugSepOctNovDec"


def format_header_time(local_epoch: int) -> tuple[str, str]:
    """Return the header's time and date for ``local_epoch``, e.g. ``("13:08", "Mon 2 Nov")``."""
    fields = time.gmtime(local_epoch)
    month, mday, hour, minute = fields[1:5]
    weekday_start = 3 * fields[6]
    month_start = 3 * (month - 1)
    weekday = WEEKDAY_NAMES[weekday_start:weekday_start + 3]
    return f"{hour:02}:{minute:02}", weekday + " " + str(mday) + " " + MONTH_NAMES[month_start:month_start + 3]
