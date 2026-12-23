import pytest

from artemis.agents.flash.after_wait import AfterWaitMixin


@pytest.fixture(autouse=True)
def _nobody_touched_the_phone(monkeypatch):
    """Runners without a device: the screen is the same when the user answers a card. ``flash_phone.Phone`` puts the
    real reading back, for tests where the user does touch the phone."""

    async def unchanged(self, state):
        return False

    monkeypatch.setattr(AfterWaitMixin, "_read_after_wait", unchanged)
