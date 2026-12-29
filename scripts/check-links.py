"""Offline checks for the handbook's inline Markdown links and ATX headings."""
import argparse
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


def scan(page):
    anchors = set()
    links = []
    fence = ""
    for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
            continue
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            fence = marker[1]
            continue

        heading = re.match(r"^ {0,3}#{1,6}\s+(.+)", line)
        if heading:
            # GitHub keeps repeated spaces around stripped punctuation as
            # repeated dashes, and appends a suffix to duplicate headings.
            title = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", heading[1].strip())
            slug = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
            anchor = slug
            index = 0
            while anchor in anchors:
                index += 1
                anchor = f"{slug}-{index}"
            anchors.add(anchor)

        text = re.sub(r"(`+).*?\1", "", line)
        for link in re.findall(r'\]\(([^\s()]+)(?:\s+"[^"]*")?\)', text):
            links.append((number, link))
    if fence:
        raise SystemExit(f"{page}: unclosed code fence")
    return anchors, links


def source_pages(framework):
    for name in ("README.md", "CHANGELOG.md", "AGENTS.md"):
        yield framework / name
    yield from sorted((framework / "src/scaffold").glob("*.md.tmpl"))
    yield from sorted((framework / "src/internal/skills/catalog").rglob("*.md"))


def check(root, framework):
    index = root / "README.md"
    pages = {page: scan(page) for page in sorted(root.rglob("*.md"))}
    if index not in pages:
        raise SystemExit("Missing README.md")
    topics = {index}
    errors = []
    local = outgoing = incoming = 0

    def validate(base, target, fragment, origin):
        target = target.resolve()
        if not target.is_relative_to(base) or not target.is_file():
            errors.append(f"{origin} (missing or outside repository)")
        elif fragment:
            anchors = pages[target][0] if target in pages else scan(target)[0]
            if unquote(fragment) not in anchors:
                errors.append(f"{origin} (unknown heading)")

    for page, (_, links) in pages.items():
        for number, link in links:
            url = urlsplit(link)
            path = unquote(url.path)
            origin = f"{page.relative_to(root)}:{number}: {link}"
            if not url.netloc and not url.scheme:
                target = page.parent / path if path else page
                if page == index:
                    topics.add(target.resolve())
                validate(root, target, url.fragment, origin)
                local += 1
            elif framework and url.netloc == "github.com" and path.startswith("/hyperf/hf/blob/main/"):
                target = framework / path.removeprefix("/hyperf/hf/blob/main/")
                validate(framework, target, url.fragment, origin)
                outgoing += 1

    for page in sorted(pages.keys() - topics):
        errors.append(f"Missing README.md entry for {page.relative_to(root)}")

    if framework:
        for page in source_pages(framework):
            for number, link in scan(page)[1]:
                url = urlsplit(link)
                path = unquote(url.path)
                origin = f"hf/{page.relative_to(framework)}:{number}: {link}"
                if url.netloc == "github.com" and path.startswith("/hyperf/hf-docs/blob/main/"):
                    target = root / path.removeprefix("/hyperf/hf-docs/blob/main/")
                elif not url.netloc and not url.scheme and path.startswith("docs/"):
                    # Also check pre-migration HF revisions against both copies.
                    validate(framework, page.parent / path, url.fragment, origin)
                    target = root / path.removeprefix("docs/")
                else:
                    continue
                validate(root, target, url.fragment, origin)
                incoming += 1
        if not incoming:
            errors.append("No handbook links found in HF")

    if errors:
        raise SystemExit("\n".join(errors))
    print(f"{len(pages)} pages, {local} local links checked")
    if framework:
        print(f"HF links checked against {framework}: {outgoing} outgoing, {incoming} incoming")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--framework", type=Path, help="check HF source links against this checkout")
    args = parser.parse_args()
    check(Path(__file__).resolve().parents[1], args.framework.resolve() if args.framework else None)
