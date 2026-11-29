"""App names resolve to an installed package without the LLM when unambiguous."""

from third_party.mobile_use.tools.mobile.launch_app import match_package_by_name

PKGS = {
    "com.shopee.vn",
    "com.grabtaxi.passenger",
    "xyz.be.customer",
    "xyz.be.cake",
    "com.google.android.youtube",
    "com.google.android.apps.youtube.music",
    "com.bachhoaxanh",
}


def test_unique_segment_match():
    assert match_package_by_name("Shopee", PKGS) == "com.shopee.vn"


def test_unique_substring_match():
    assert match_package_by_name("Grab", PKGS) == "com.grabtaxi.passenger"
    assert match_package_by_name("Bach hoa xanh", PKGS) == "com.bachhoaxanh"


def test_ambiguous_or_short_names_go_to_llm():
    assert match_package_by_name("YouTube", PKGS) is None  # two packages
    assert match_package_by_name("Be", PKGS) is None  # too short
    assert match_package_by_name("Lazada", PKGS) is None  # not installed


def test_find_package_prefers_launchable_over_provider(monkeypatch):
    """A system provider sharing the app's name segment is never chosen (it has
    no launcher activity), and the match needs no LLM call."""
    import asyncio
    from types import SimpleNamespace

    import third_party.mobile_use.tools.mobile.launch_app as la

    installed = "com.android.providers.contacts\ncom.google.android.contacts\ncom.google.android.deskclock"

    async def fake_list(ctx):
        return installed

    async def fake_launchable(ctx):
        return {"com.google.android.contacts", "com.google.android.deskclock"}

    async def no_hopper(**kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("Hopper LLM must not be called for a unique launchable match")

    monkeypatch.setattr(la, "list_packages_async", fake_list)
    monkeypatch.setattr(la, "list_launchable_packages_async", fake_launchable)
    monkeypatch.setattr(la, "hopper", no_hopper)
    ctx = SimpleNamespace(package_cache={})
    assert asyncio.run(la.find_package(ctx, "Contacts")) == "com.google.android.contacts"


def test_find_package_falls_back_to_all_packages_when_launcher_query_fails(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import third_party.mobile_use.tools.mobile.launch_app as la

    async def fake_list(ctx):
        return "com.shopee.vn\ncom.google.android.youtube"

    async def empty_launchable(ctx):
        return set()

    monkeypatch.setattr(la, "list_packages_async", fake_list)
    monkeypatch.setattr(la, "list_launchable_packages_async", empty_launchable)
    ctx = SimpleNamespace(package_cache={})
    assert asyncio.run(la.find_package(ctx, "Shopee")) == "com.shopee.vn"
