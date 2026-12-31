import pytest
from playwright.sync_api import Page, expect
from pytest_django.live_server_helper import LiveServer

LOAD_INTO_PAGE = """
async () => {
    const target = document.createElement("div");
    document.body.append(target);
    await htmx.ajax("GET", "/examples/components/help/", { target });
}
"""


@pytest.mark.acceptance
@pytest.mark.order("last")
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("swap_before", [False, True])
def test_static_dialog_stays_open_on_click_outside(
    live_server: LiveServer, page: Page, swap_before: bool
):
    page.goto(live_server.url + "/examples/components/")
    if swap_before:
        page.evaluate(LOAD_INTO_PAGE)

    page.get_by_role("button", name="Open static dialog").click()
    textarea = page.get_by_label("A click outside of the dialog does not close it")
    # The dialog focuses its first field once it is fully shown and can be closed
    expect(textarea).to_be_focused()
    textarea.fill("some text")
    page.mouse.click(5, 5)

    # Closing is animated, so give it the time to happen
    page.wait_for_timeout(1000)
    expect(textarea).to_be_visible()
    expect(textarea).to_have_value("some text")


@pytest.mark.acceptance
@pytest.mark.order("last")
@pytest.mark.django_db(transaction=True)
def test_dialog_closes_on_click_outside_after_a_static_one(live_server: LiveServer, page: Page):
    page.goto(live_server.url + "/examples/components/")
    dialog = page.locator("#htmx-modal")

    page.get_by_role("button", name="Open static dialog").click()
    expect(dialog.get_by_role("textbox")).to_be_focused()
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).not_to_be_visible()

    page.locator("button[hx-get='/examples/components/help/']").click()
    expect(dialog).to_contain_text("Components Help")
    page.wait_for_timeout(500)
    page.mouse.click(5, 5)
    expect(dialog).not_to_be_visible()
