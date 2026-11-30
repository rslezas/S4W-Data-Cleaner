import csv
import json
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# Locate the repository data folder
site_root = Path(__file__).resolve().parents[2]
data_folder = site_root / "data"

input_file = data_folder / "processed_observations.csv"
output_file = data_folder / "google_photos_link_report.csv"

# Only links starting with these are checked (short links redirect to photos.google.com)
prefixes = (
    "https://photos.google.com/",
    "https://photos.app.goo.gl/",
)

# Text Google Photos shows for links that no longer work (lowercase, English only)
broken_messages = [
    "photo not found",
    "album not found",
    "this album is no longer available",
    "this photo is no longer available",
]

# Time limits in milliseconds
PAGE_TIMEOUT_MS = 30000   # loading the page
WAIT_MS = 10000           # waiting for an error message to appear after loading

# Script that runs on every page load and records any error message that appears, even briefly.
# The message list is filled in from broken_messages, so it is only defined once.
DETECT_SCRIPT = """
    window.detectedPhotoErrors = [];

    const messages = __MESSAGES__;

    const observer = new MutationObserver(() => {
        const text = document.body?.innerText?.toLowerCase() || "";

        for (const message of messages) {
            if (text.includes(message) &&
                !window.detectedPhotoErrors.includes(message)) {
                window.detectedPhotoErrors.push(message);
            }
        }
    });

    observer.observe(document, {
        childList: true,
        subtree: true,
        characterData: true
    });
""".replace("__MESSAGES__", json.dumps(broken_messages))


###### Collect Links ######

def collect_links():
    links = set()

    with input_file.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)

        for row in reader:
            for field in ("source_url", "image_url", "additional_source_urls"):
                value = (row.get(field) or "").strip()

                # Additional photo URLs are separated by |
                for item in value.split("|"):
                    url = item.strip()

                    if url.startswith(prefixes):
                        links.add(url)

    return sorted(links)


###### Check One Link ######

def check_link(context, url):
    # Use a fresh page for every link, so a crash or leftover script can't affect the next one
    page = context.new_page()

    try:
        page.add_init_script(DETECT_SCRIPT)

        response = page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=PAGE_TIMEOUT_MS,
        )

        # Wait for an error message, stopping early as soon as one appears
        try:
            page.wait_for_function(
                "window.detectedPhotoErrors && window.detectedPhotoErrors.length > 0",
                timeout=WAIT_MS,
            )
        except PlaywrightTimeoutError:
            pass  # No message appeared during the wait

        errors = page.evaluate("window.detectedPhotoErrors || []")

        if errors:
            return "BROKEN", "Google Photos displayed: " + ", ".join(errors)

        # Private links are redirected to a Google sign-in page, which visitors cannot use
        final_url = page.url

        if "accounts.google.com" in final_url:
            return "BROKEN", "Redirected to Google sign-in (link is not public)"

        if "consent.google.com" in final_url:
            return "UNCERTAIN", "Google consent page blocked the check"

        if response and response.status >= 400:
            return "UNCERTAIN", f"HTTP status {response.status}"

        return "UNCERTAIN", "No missing-photo message detected"

    except PlaywrightTimeoutError:
        return "UNCERTAIN", "Page timed out"

    except Exception as error:
        return "UNCERTAIN", str(error)[:200]

    finally:
        page.close()


###### Main ######

def main():
    links = collect_links()

    print(f"Found {len(links)} unique Google Photos links.")

    results = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)

        # English, so the error messages above match
        context = browser.new_context(locale="en-US")

        try:
            for index, url in enumerate(links, start=1):
                status, reason = check_link(context, url)

                results.append({
                    "url": url,
                    "status": status,
                    "reason": reason,
                })

                print(f"[{index}/{len(links)}] {status}: {url}")

        except KeyboardInterrupt:
            print("\nInterrupted; saving the results so far.")

        finally:
            context.close()
            browser.close()

    # Save the report
    with output_file.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=["url", "status", "reason"],
        )
        writer.writeheader()
        writer.writerows(results)

    print(f"\nReport saved to: {output_file}")
    print(f"Broken: {sum(r['status'] == 'BROKEN' for r in results)}")
    print(f"Uncertain: {sum(r['status'] == 'UNCERTAIN' for r in results)}")


if __name__ == "__main__":
    main()