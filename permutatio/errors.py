"""Errors raised when a rule refuses an action.

A refusal never fails silently: each error names the rule that refused.
"""


class PermutatioError(Exception):
    """Base class for every refusal."""


class UnbalancedPosting(PermutatioError):
    """A posting set does not balance within one legal entity (charter rule B17)."""


class InterEntityNotPermitted(PermutatioError):
    """A posting set crosses legal entities that are not a permitted pair (rule B17)."""


class DisabledProduct(PermutatioError):
    """A product, corridor or currency leg is disabled (rules B15 and B28)."""


class BlockedPropertyViolation(PermutatioError):
    """Blocked property moved without authorized disposition evidence (rule B29)."""


class UnknownAccount(PermutatioError):
    """A posting refers to an account that is not registered."""


class ReplayMismatch(PermutatioError):
    """Replaying a recorded decision produced a different result (rule B22)."""


class IdempotencyKeyReused(PermutatioError):
    """The same idempotency key was presented with different content (review CTRL-1, F05)."""
