from array import array

from micropython import const

# Fills a slot no commit has reached, and stands for a sample the reading lacks.  Its value is the smallest small
# int, so it lies below every other sample and reading it back from an array doesn't allocate.
MISSING = const(-0x40000000)


class SampleHistory:
    """A sensor's live reading, and the last ``capacity`` samples of each of its metrics: ``samples[m]`` is metric
    ``m``'s array, oldest first.

    ``get_live_reading()`` returns the sensor's latest reading, which no commit may have sampled yet.
    ``encode_reading(reading)`` must return the reading's samples, an int per metric from ``MISSING`` to
    ``-MISSING - 1`` (small ints, so reading them back doesn't allocate); the first reading's samples set how many
    metrics there are.  Slots no commit has reached hold ``MISSING``.  Construction commits once, so
    ``get_live_reading`` must return a valid reading by then.  Raises ``ValueError`` if ``capacity`` or
    ``ticks_per_commit`` is below 1.

    Owns no timer: ``tick()`` must be called periodically.  Each commit
    increments ``commit_count`` and shifts every array in place, so a
    reference to one stays valid; a reader may overwrite its newest sample.
    Only ``get_live_reading()`` and ``encode_reading()`` can make a commit
    raise, so it either completes or, if one of them raises, changes nothing.
    """

    def __init__(
        self,
        get_live_reading,  # () -> tuple
        encode_reading,  # (tuple) -> tuple[int, ...]
        *,
        capacity: int,
        ticks_per_commit: int,
    ) -> None:
        if capacity < 1:
            raise ValueError("SampleHistory capacity must be >= 1")
        if ticks_per_commit < 1:
            raise ValueError("SampleHistory ticks_per_commit must be >= 1")

        self.get_live_reading = get_live_reading
        self._encode_reading = encode_reading
        self._ticks_per_commit = ticks_per_commit
        self._ticks_since_commit = 0
        reading_samples = encode_reading(get_live_reading())
        self.samples = tuple(array("i", [MISSING] * capacity) for _ in range(len(reading_samples)))
        self.commit_count = 0
        self._commit(reading_samples)

    def tick(self) -> None:
        self._ticks_since_commit += 1
        if self._ticks_since_commit >= self._ticks_per_commit:
            self._ticks_since_commit = 0
            self._commit(self._encode_reading(self.get_live_reading()))

    def _commit(self, reading_samples: tuple[int, ...]) -> None:
        samples = self.samples
        for i in range(len(samples)):
            metric = samples[i]
            # Not a slice copy, which would allocate.
            for j in range(len(metric) - 1):
                metric[j] = metric[j + 1]
            metric[-1] = reading_samples[i]
        self.commit_count += 1
