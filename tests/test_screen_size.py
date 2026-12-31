"""Browserless profiles open at their own window size; Claude's clicks assume Relay's."""
import contextlib
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from relay.igbrowser import agent, profile


class ScreenSizeTests(unittest.TestCase):
    def test_page_is_resized_before_instagram_loads(self):
        page = MagicMock()
        page.url = profile.HOME
        page.goto.return_value = NS(status=200)

        @contextlib.contextmanager
        def context(name):
            yield NS(pages=[page])

        with patch.object(profile, "persistent_context", context), \
                patch.object(profile, "locked", lambda key: contextlib.nullcontext()), \
                patch.object(profile, "ensure_signed_in"):
            with profile.session("1", profile_name="saved"):
                pass
        calls = [call[0] for call in page.method_calls]
        self.assertLess(calls.index("set_viewport_size"), calls.index("goto"))
        page.set_viewport_size.assert_called_once_with({"width": 1280, "height": 800})


class ComposerShortcutTests(unittest.TestCase):
    """What the live page showed: a notification popup on load, and a Create icon labelled "Post"."""

    def test_popup_is_dismissed_and_post_icon_opens_the_composer(self):
        clicked, selectors = [], []
        popup = {"open": True}
        dialog, not_now, create, select = MagicMock(), MagicMock(), MagicMock(), MagicMock()
        dialog.count.side_effect = lambda: 1 if popup["open"] or "create" in clicked else 0
        dialog.filter.return_value.get_by_text.return_value = select

        def dismiss(**kwargs):
            popup["open"] = False
            clicked.append("not now")
        not_now.count.return_value = 1
        not_now.click.side_effect = dismiss
        create.click.side_effect = lambda **kwargs: clicked.append("create")
        select.click.side_effect = lambda **kwargs: clicked.append("select")
        page = MagicMock()
        page.url = profile.HOME
        page.is_closed.return_value = False

        def locate(selector):
            selectors.append(selector)
            return dialog if "dialog" in selector else create
        page.locator.side_effect = locate
        page.get_by_role.return_value = not_now
        agent.Executor(NS(pages=[page]), page, [], "poster.jpg").prepare_photo()
        self.assertEqual(clicked, ["not now", "create", "select"])
        self.assertTrue(any('aria-label="Post"' in s for s in selectors))
        page.get_by_role.assert_any_call("button", name="Not Now", exact=True)


class CropShortcutTests(unittest.TestCase):
    """The crop dialog also has "Crop square/portrait/landscape icon" images, so match the button exactly."""

    def test_original_is_chosen_through_the_select_crop_button(self):
        selectors = []
        dialog = MagicMock()
        page = MagicMock()
        page.is_closed.return_value = False
        page.url = profile.HOME
        executor = agent.Executor(NS(pages=[page]), page, [], "poster.jpg")
        executor.crop_dialog = lambda: dialog

        def locate(selector):
            selectors.append(selector)
            return MagicMock()
        dialog.locator.side_effect = locate
        executor.select_original()
        self.assertEqual(selectors, ['svg[aria-label="Select crop" i]'])
        dialog.get_by_text.assert_called_once_with("Original", exact=True)
