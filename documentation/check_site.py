"""Check the rendered publication contract, including canonical URLs and search."""

import json
import re
import struct
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

# The published documentation's default version, which llms.txt and the agent prompt name.
LATEST = "https://pytest-quint-connect.readthedocs.io/en/latest/"


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical = []
        self.description = []
        self.social = []
        self.social_images = []
        self.icons = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "link" and values.get("rel") == "canonical":
            self.canonical.append(values.get("href", ""))
        if tag == "meta" and values.get("name") == "description":
            self.description.append(values.get("content", ""))
        if tag == "link" and values.get("rel") == "icon":
            self.icons.append(values.get("href", ""))
        if tag == "meta" and values.get("property") == "og:image":
            self.social_images.append(values.get("content", ""))
        if tag == "meta" and values.get("property") == "og:url":
            self.social.append(values.get("content", ""))


def main():
    root = Path(__file__).resolve().parents[1]
    site = root / "site"
    canonical_urls = set()
    pages = list(site.rglob("index.html"))
    assert pages, "Build the site before validating it"
    for page in pages:
        metadata = Metadata()
        metadata.feed(page.read_text(encoding="utf-8"))
        assert len(metadata.canonical) == 1, f"{page}: expected one canonical URL"
        canonical = metadata.canonical[0]
        parsed = urlsplit(canonical)
        assert parsed.scheme == "https" and parsed.netloc, f"{page}: invalid canonical"
        assert canonical not in canonical_urls, f"{page}: duplicate canonical"
        canonical_urls.add(canonical)
        assert metadata.description and metadata.description[0].strip(), f"{page}: missing description"
        assert metadata.social == [canonical], f"{page}: inconsistent social URL"
        assert len(metadata.social_images) == 1, f"{page}: missing social image"
        image_url = urlsplit(metadata.social_images[0])
        assert image_url.scheme == "https" and image_url.netloc == parsed.netloc
        assert image_url.path.endswith("/assets/social-preview.png")
        expected_social_version = sha256((site / "assets/social-preview.png").read_bytes()).hexdigest()[:12]
        assert image_url.query == f"v={expected_social_version}", f"{page}: stale social card"
        assert len(metadata.icons) == 1, f"{page}: missing favicon"
        expected_icon_version = sha256((site / "assets/icon.png").read_bytes()).hexdigest()[:12]
        assert urlsplit(metadata.icons[0]).query == f"v={expected_icon_version}", f"{page}: stale favicon"
        assert (page.parent / urlsplit(metadata.icons[0]).path).resolve() == (site / "assets/icon.png").resolve()
    for name, size in (("icon.png", (256, 256)), ("social-preview.png", (1280, 640))):
        image = (site / "assets" / name).read_bytes()
        assert image[:8] == b"\x89PNG\r\n\x1a\n", f"{name}: invalid PNG"
        assert struct.unpack(">II", image[16:24]) == size, f"{name}: wrong dimensions"
        assert len(image) < 1_000_000, f"{name}: exceeds GitHub social image limit"
    sitemap = ElementTree.parse(site / "sitemap.xml")
    locations = {node.text for node in sitemap.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
    assert canonical_urls <= locations, "Published pages missing from sitemap"
    search = json.loads((site / "search/search_index.json").read_text(encoding="utf-8"))
    assert len(search["docs"]) >= len(pages), "Search index does not cover the published pages"
    assert not any("/work-in-progress/" in url or "/plans/" in url for url in locations)
    check_agent_files(root, site)
    check_adoption_guidance(root)
    print(f"Validated {len(pages)} pages: canonical, descriptions, social metadata, sitemap, search, agent files")


def check_agent_files(root, site):
    """The raw files agents are pointed at: published skills and llms.txt, at the site root."""
    raw_skills = (
        ("agent-setup.md", "skills/pytest-quint-connect/SKILL.md"),
        ("agent-interview.md", "skills/quint-domain-interview/SKILL.md"),
        ("agent-review.md", "skills/quint-contract-review/SKILL.md"),
    )
    for published, source in raw_skills:
        built_file = site / published
        assert built_file.is_file(), f"{published} missing from the site root"
        assert built_file.read_bytes() == (root / source).read_bytes(), f"stale {published}"
        # Served raw, so no link rewriting reaches it: every link must be absolute, and one into the published
        # documentation must name a page or file this build produced and, with a fragment, a heading on that page.
        for target in re.findall(r"\]\(([^)\s]+)\)", built_file.read_text(encoding="utf-8")):
            assert urlsplit(target).scheme == "https", f"{published}: relative link {target}"
            if target.startswith(LATEST):
                path, _, fragment = target[len(LATEST) :].partition("#")
                built = site / path if path.endswith(".md") else site / path / "index.html"
                assert built.is_file(), f"{published}: {target} is not in the built site"
                if fragment:
                    assert f'id="{fragment}"' in built.read_text(encoding="utf-8"), f"{published}: no heading {target}"
    llms = site / "llms.txt"
    assert llms.is_file(), "llms.txt missing from the site root"
    text = llms.read_text(encoding="utf-8")
    assert text.startswith("# pytest-quint-connect\n\n> "), "llms.txt: needs an H1 and a blockquote summary"
    assert "## Optional" in text
    for published, _ in raw_skills:
        assert f"/{published}" in text, f"llms.txt: missing /{published}"
    # Links into the published documentation must name a page or file this build produced.
    for target in re.findall(r"\]\((https://[^)\s]+)\)", text):
        if target.startswith(LATEST):
            relative = target[len(LATEST) :]
            built = site / relative if relative.endswith(".md") else site / relative / "index.html"
            assert built.is_file(), f"llms.txt: {target} is not in the built site"


# The first major of each Action that runs on Node.js 24. Older majors run on Node.js 20, which GitHub deprecates
# and warns about on every run: an adopter copying a workflow from these pages must not inherit that warning.
NODE_24_MAJORS = {
    "actions/cache": 5,
    "actions/checkout": 5,
    "actions/download-artifact": 7,
    "actions/github-script": 8,
    "actions/setup-node": 5,
    "actions/setup-python": 6,
    "actions/upload-artifact": 6,
    "astral-sh/setup-uv": 7,
}


def check_adoption_guidance(root):
    """What an adopting agent copies: workflows on Node.js 24, both tox spellings, and a README fill with the sign."""
    skill = root / "skills/pytest-quint-connect/SKILL.md"
    copied = [skill, root / "README.md", root / "report/action.yml", *sorted((root / "docs").glob("*.md"))]
    for source in copied:
        text = source.read_text(encoding="utf-8")
        for action, major in re.findall(r"uses: ([\w.-]+/[\w.-]+)@v(\d+)\b", text):
            floor = NODE_24_MAJORS.get(action)
            assert floor is None or int(major) >= floor, f"{source.name}: {action}@v{major} runs on Node.js 20"
        # tox 3 files say envlist, tox 4's documentation env_list: name both wherever the list is mentioned.
        if "`env_list`" in text:
            assert "`envlist`" in text, f"{source.name}: names tox's env_list without the envlist spelling"
    # The report action only checks the README block, so the fill command the skill gives is the only place a
    # counter sign gets in.
    fills = [line for line in skill.read_text(encoding="utf-8").splitlines() if "--readme <file>" in line]
    assert fills and all("--counter-sign" in line for line in fills), "SKILL.md: README fill without --counter-sign"


if __name__ == "__main__":
    main()
