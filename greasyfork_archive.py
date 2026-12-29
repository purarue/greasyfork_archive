import sys
import json
import time
from typing import Any
from collections.abc import Callable, Mapping

import click
import requests
import bs4
import backoff  # type: ignore[import]

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.14; rv:68.0) Gecko/20100101 Firefox/68.0"
)
BASE_GREASYFORK_URL = "https://greasyfork.org"
BASE_GREASYFORK_ENGLISH_URL = f"{BASE_GREASYFORK_URL}/en"
BASE_USER_URL = f"{BASE_GREASYFORK_ENGLISH_URL}/users"
get_user_url: Callable[[int], str] = lambda user_id: f"{BASE_USER_URL}/{user_id}"


def prepend_greasyfork_base(url: str) -> str:
    if not url.startswith(BASE_GREASYFORK_URL):
        return f"{BASE_GREASYFORK_URL}/{url}"
    return url


def backoff_hdlr(details: Mapping[str, Any]) -> None:
    click.echo(
        "Backing off {wait:0.1f} seconds afters {tries} tries "
        "calling function {target} with args {args} and kwargs "
        "{kwargs}".format(**details),
        err=True,
    )


@backoff.on_exception(
    backoff.constant,
    requests.exceptions.RequestException,
    interval=5,
    max_tries=3,
    jitter=None,
    on_backoff=backoff_hdlr,
)
def request_url(url: str) -> requests.Response:
    time.sleep(2)
    resp: requests.Response = requests.get(url, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    return resp


def _attribute(tag: bs4.Tag, name: str) -> str:
    value = tag[name]
    if not isinstance(value, str):
        raise TypeError(f"Expected a single string for {name}")
    return value


class UserScript:
    """
    takes an HTML li userscipt element as input and converts
    extracts data from it
    """

    attrs = [
        "script_id",
        "script_name",
        "script_authors",
        "daily_installs",
        "total_installs",
        "rating_score",
        "created_date",
        "updated_date",
        "script_type",
        "script_version",
        "sensitive",
        "language",
        "css_available_as_js",
        "description",
        "url",
        "code",
    ]

    def __init__(self, userscript_list_element: bs4.Tag):
        self.el = userscript_list_element

        link = self.el.select_one("a[href]")
        assert link is not None
        self.url = prepend_greasyfork_base(_attribute(link, "href"))
        description = self.el.select("span.description")
        assert len(description) == 1
        self.description = description[0].text.strip()

        try:
            self.script_id: int = int(_attribute(self.el, "data-script-id"))
            self.script_name: str = _attribute(self.el, "data-script-name")
            self.script_authors: Mapping[int, str] = json.loads(
                _attribute(self.el, "data-script-authors")
            )
            self.daily_installs: int = int(
                _attribute(self.el, "data-script-daily-installs")
            )
            self.total_installs: int = int(
                _attribute(self.el, "data-script-total-installs")
            )
            self.rating_score: float = float(
                _attribute(self.el, "data-script-rating-score")
            )
            self.created_date: str = _attribute(self.el, "data-script-created-date")
            self.updated_date: str = _attribute(self.el, "data-script-updated-date")
            self.script_type: str = _attribute(self.el, "data-script-type")
            self.script_version: str = _attribute(self.el, "data-script-version")
            self.sensitive: bool = _attribute(self.el, "data-sensitive") == "true"
            self.language: str = _attribute(self.el, "data-script-language")
            self.css_available_as_js: bool = (
                _attribute(self.el, "data-css-available-as-js") == "true"
            )
        except KeyError as k:
            click.echo(
                f"Could not find data-attribute '{str(k)}' in list element",
                err=True,
            )
            sys.exit(1)
        self.code = None
        raw_code_link = self.get_raw_script_code_link()
        if raw_code_link is not None:
            self.code = request_url(raw_code_link).text

    def __repr__(self) -> str:
        assert self.__class__.attrs is not None  # type: ignore

        return "{}({})".format(
            self.__class__.__name__,
            ", ".join(
                [
                    f"{a}={repr(getattr(self, a, None))}"
                    for a in self.__class__.attrs  # type: ignore
                ]
            ),
        )

    def __str__(self) -> str:
        return self.__repr__()

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__class__.attrs}

    @property
    def code_url(self) -> str:
        return f"{self.url}/code"

    def get_raw_script_code_link(self) -> str | None:
        resp: requests.Response = request_url(self.code_url)
        code_soup = bs4.BeautifulSoup(resp.text, "html.parser")
        install_link = code_soup.select_one("a.install-link[href]")
        if install_link is None:
            return None
        return prepend_greasyfork_base(_attribute(install_link, "href"))


def get_user_scripts(user_url: str) -> list[bs4.Tag]:
    """Request and select the li items representing each script"""
    user_page: requests.Response = request_url(user_url)
    user_soup: bs4.BeautifulSoup = bs4.BeautifulSoup(user_page.text, "html.parser")
    return user_soup.select("ol#user-script-list > li")


def main_wrapper(greasyfork_user_id: int, output_file: str) -> int:
    script_html_elements = get_user_scripts(get_user_url(greasyfork_user_id))
    script_items: list[UserScript] = list(
        map(lambda el: UserScript(el), script_html_elements)
    )
    json_dict: dict[str, list[dict[str, Any]]] = {
        "greasyfork_scripts": list(map(lambda s: s.to_dict(), script_items))
    }
    if output_file:
        with open(output_file, "w") as jf:
            json.dump(json_dict, jf)
    else:
        print(json.dumps(json_dict))
    return 0


@click.command()
@click.argument("GREASYFORK_USER_ID", required=True, type=int)
@click.option(
    "--output-file",
    required=True,
    type=click.Path(),
    help="JSON filepath to output scraped data to",
)
def main(greasyfork_user_id: int, output_file: str) -> None:
    sys.exit(main_wrapper(greasyfork_user_id, output_file))


if __name__ == "__main__":
    main()
