"""How long does this provider usually take?"""


class ServiceTime:
    """A running mean and mean deviation, updated like TCP's retransmission timer (RFC 6298)."""

    def __init__(self, deviations=2.0, probe_after=5.0):
        self.deviations = deviations
        self.probe_after = probe_after
        self.mean = None
        self.deviation = 0.0
        self.measured_at = 0.0
        self.start_over = False

    def observe(self, seconds, now):
        self.measured_at = now
        if self.mean is None or self.start_over:
            self.mean, self.deviation = seconds, seconds / 2
            self.start_over = False
            return
        self.deviation += (abs(seconds - self.mean) - self.deviation) / 4
        self.mean += (seconds - self.mean) / 8

    def observe_unfinished(self, seconds, now):
        """The work was stopped, so it would have taken at least this long. Shorter than usual teaches nothing."""
        if self.mean is None or seconds > self.mean:
            self.observe(seconds, now)

    @property
    def cautious(self):
        return self.mean + self.deviations * self.deviation

    def take_probe(self, now):
        """True once per `probe_after` seconds without a measurement, so a bad estimate cannot last forever.

        What the probe measures replaces the old estimate. Averaged in, one good result would barely move it.
        """
        if now - self.measured_at < self.probe_after:
            return False
        self.measured_at = now
        self.start_over = True
        return True
