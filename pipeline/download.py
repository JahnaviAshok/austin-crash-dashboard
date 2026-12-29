"""Download a file, and try again when the other site has a short problem."""
import http.client
import time
import urllib.error
import urllib.parse
import urllib.request

WAITS = [5, 15, 45, 90]  # seconds between the five tries


def fetch(url):
    """Return the text at this address. Raises RuntimeError, naming the site, if it cannot be downloaded."""
    site = urllib.parse.urlsplit(url).hostname
    for wait in WAITS + [None]:
        try:
            with urllib.request.urlopen(url, timeout=180) as response:
                return response.read().decode("utf-8")
        except (OSError, http.client.HTTPException) as error:  # includes HTTP errors, lost connections and timeouts
            code = getattr(error, "code", None)
            if code and code < 500 and code != 429:  # such as 404: asking again will not help
                raise RuntimeError(f"{site} refused the download: {error}") from error
            if wait is None:
                raise RuntimeError(f"{site} did not answer after {len(WAITS) + 1} tries. The last problem: {error}") from error
            print(f"{site}: {error}. Trying again in {wait} seconds.", flush=True)
            time.sleep(wait)
