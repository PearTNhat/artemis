"""R1: each stored screenshot keeps the UI tree read from it (run f8fa4fee: the pre image of a step carried the
tree of the screen after the action, so replay showed every SVG one step late)."""

from __future__ import annotations

import io
from unittest.mock import MagicMock

from PIL import Image

from artemis.context import ArtemisContext
from artemis.data_engine.engine import DataEngine


def _jpeg(color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 128), color).save(buf, format="JPEG")
    return buf.getvalue()


def _engine(tmp_path):
    ctx = MagicMock(spec=ArtemisContext)
    ctx.execution_setup = MagicMock(traces_path=str(tmp_path))
    ctx.device = None
    engine = DataEngine(ctx)
    engine.start_session("r1")
    return engine


def _flush(engine):
    for t in list(engine._pending_threads):
        t.join()


def _tree(engine, image_bytes):
    import hashlib

    return engine.storage.get_image(hashlib.sha256(image_bytes).hexdigest()).ui_tree


def test_pre_and_post_images_keep_their_own_trees_across_consecutive_steps(tmp_path):
    engine = _engine(tmp_path)
    store, grid, detail = _jpeg("red"), _jpeg("green"), _jpeg("blue")
    engine.record_step(pre_screenshot_bytes=store, post_screenshot_bytes=grid, ui_tree="STORE", post_ui_tree="GRID",
                       action_taken={"action": "swipe"})
    _flush(engine)
    engine.record_step(pre_screenshot_bytes=grid, post_screenshot_bytes=detail, ui_tree="GRID",
                       post_ui_tree="DETAIL", action_taken={"action": "click"})
    _flush(engine)
    assert (_tree(engine, store), _tree(engine, grid), _tree(engine, detail)) == ("STORE", "GRID", "DETAIL")


def test_a_step_without_a_post_tree_leaves_the_post_image_for_the_next_step(tmp_path):
    engine = _engine(tmp_path)
    a, b = _jpeg("red"), _jpeg("green")
    engine.record_step(pre_screenshot_bytes=a, post_screenshot_bytes=b, ui_tree="A", action_taken={"action": "x"})
    _flush(engine)
    assert _tree(engine, b) is None
    engine.record_step(pre_screenshot_bytes=b, ui_tree="B", action_taken={"action": "y"})
    _flush(engine)
    assert (_tree(engine, a), _tree(engine, b)) == ("A", "B")


def test_internal_steps_store_the_swipe_tree_on_the_post_image(tmp_path):
    from artemis.agents.flash.form_applier import record_internal_step

    engine = _engine(tmp_path)
    pre, post = _jpeg("red"), _jpeg("green")
    record_internal_step(MagicMock(data_engine=engine), action="swipe", args={}, coordinates=None,
                         pre_shot=pre, post_shot=post, result_text="", post_ui_tree="AFTER")
    _flush(engine)
    assert (_tree(engine, pre), _tree(engine, post)) == (None, "AFTER")
