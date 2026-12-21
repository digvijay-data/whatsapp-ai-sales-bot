"""Capture README screenshots and the demo GIF from a running Streamlit app.

    pip install playwright pillow
    streamlit run app/streamlit_app.py &
    python scripts/screenshots.py --url http://localhost:8501 --chrome /usr/bin/google-chrome
"""

from __future__ import annotations

import argparse
import io
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
frames: list[Image.Image] = []


def settle(page: Page, wait: float = 1.2) -> None:
    time.sleep(0.4)
    for _ in range(40):
        if page.locator('[data-testid="stStatusWidget"]').count() == 0:
            break
        time.sleep(0.25)
    time.sleep(wait)


def frame(page: Page, hold: int = 1) -> None:
    page.evaluate("document.querySelector('[data-testid=\"stMain\"]')?.scrollTo(0, 0); window.scrollTo(0, 0)")
    img = Image.open(io.BytesIO(page.screenshot(type="jpeg", quality=80, clip={"x": 0, "y": 0, "width": 1440, "height": 900})))
    img = img.resize((1100, int(1100 * img.height / img.width)))
    frames.extend([img] * hold)


def say(page: Page, text: str) -> None:
    box = page.locator('[data-testid="stChatInputTextArea"]')
    box.fill(text)
    box.press("Enter")
    settle(page)
    frame(page, 2)


def tap(page: Page, title: str) -> None:
    page.get_by_role("button", name=title, exact=False).first.click()
    settle(page)
    frame(page, 2)


def shot(page: Page, name: str, full: bool = False) -> None:
    page.evaluate("document.querySelector('[data-testid=\"stMain\"]')?.scrollTo(0, 0); window.scrollTo(0, 0)")
    time.sleep(0.5)
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8501")
    ap.add_argument("--chrome", default=None)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        page.goto(args.url)
        page.wait_for_selector('[data-testid="stChatInputTextArea"]', timeout=90_000)
        settle(page, 2)
        if page.get_by_role("button", name="Clear this chat").count():
            tap(page, "Clear this chat")
        frame(page, 3)

        say(page, "hi")
        say(page, "bhaiya aadha kilo kaju katli aur 10 samose bhej do")
        shot(page, "01_hinglish_order")
        tap(page, "Order karein")
        say(page, "226010")
        say(page, "cod hai kya?")
        shot(page, "02_question_mid_checkout")
        say(page, "B-42, Vipul Khand 2, Gomti Nagar")
        tap(page, "Today 7-9 PM")
        tap(page, "Cash on delivery")
        shot(page, "03_order_summary")
        tap(page, "Confirm")
        frame(page, 4)
        shot(page, "04_order_confirmed")

        tap(page, "Clear this chat")
        say(page, "namaste")
        say(page, "shaadi ke liye 40 kg mithai chahiye, rate kya hoga")
        frame(page, 3)
        shot(page, "05_bulk_hot_lead")

        tap(page, "Clear this chat")
        say(page, "rasgulla kitne ka hai")
        shot(page, "06_product_card")

        for tab, name in [("Overview", "07_overview"), ("Leads", "08_leads"), ("Orders", "09_orders"), ("Inbox", "10_inbox"),
                          ("Bot quality", "11_quality")]:
            page.get_by_role("tab", name=tab, exact=False).click()
            settle(page, 2.5)
            frame(page, 4)
            shot(page, name)
        browser.close()

    if frames:
        frames[0].save(OUT / "demo.gif", save_all=True, append_images=frames[1:], duration=700, loop=0, optimize=False)
        print(f"GIF frames: {len(frames)}")


if __name__ == "__main__":
    main()
