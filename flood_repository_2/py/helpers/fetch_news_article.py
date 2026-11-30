import re
from urllib.parse import urlparse

import trafilatura
from dateutil.parser import parse
from newspaper import Article, Config

# Fetches an article's title, publication date, thumbnail, short description and source name

# Maximum number of words kept for the description
word_limit = 100

# Seconds to wait for a page to download (newspaper's default is 7)
request_timeout = 15

# Many news sites block requests that identify themselves as a script
browser_user_agent = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

###### Text Cleaning ######

def clean_text(text):
    if text is None:
        return None

    # Decode selected literal Unicode escapes without altering Nepali letters.
    replacements = {
        "200b": "\u200b",  # Zero-width space.
        "200c": "\u200c",  # Zero-width non-joiner.
        "200d": "\u200d",  # Zero-width joiner.
        "feff": "\ufeff",  # BOM / zero-width no-break space.
    }

    text = re.sub(
        r"\\u(200b|200c|200d|feff)",
        lambda match: replacements[match.group(1).lower()],
        str(text),
        flags=re.IGNORECASE,
    )

    # Remove BOM characters, but preserve joining characters.
    return text.replace("\ufeff", "").strip()

###### Article Elements ######

# Returns (title, date, thumbnail, description, source) for a news article URL
def get_article_elements(url):
    config = Config()
    config.request_timeout = request_timeout
    config.browser_user_agent = browser_user_agent

    # Download and parse the page (this raises an error if the download fails)
    article = Article(url, config=config)
    article.download()
    article.parse()

    title = clean_text(article.title)
    thumbnail = article.top_image or None
    date = article.publish_date

    # Dates are normally datetime objects already; parse them if they arrive as text
    if isinstance(date, str):
        try:
            date = parse(date, dayfirst=True) if date.strip() else None
        except (ValueError, OverflowError):
            date = None

    # Extract the main text of the article, ignoring comments, tables and images
    description = trafilatura.extract(
        article.html,
        url=url,
        output_format="txt",
        include_comments=False,
        include_tables=False,
        include_images=False,
        favor_precision=True,
    )

    # Fall back to the page's own description when no text could be extracted
    if not description:
        description = getattr(article, "meta_description", "") or ""

    # Keep only the first words; None if there is no description at all
    description = clean_text(" ".join(description.split()[:word_limit])) or None

    # The source is the website's name, without "www."
    source = (urlparse(url).hostname or "").removeprefix("www.")

    return title, date, thumbnail, description, source