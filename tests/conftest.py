"""Shared pytest configuration."""

from hypothesis import settings

# A fixed example sequence makes a property test kill or miss a mutant the same
# way on every run, so the mutation gate gives one answer for one code state.
settings.register_profile("asago", derandomize=True, deadline=None, database=None)
settings.load_profile("asago")
