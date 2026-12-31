#!/usr/bin/env python3
"""Fetch John Creamer's U.S. Census Bureau working papers and add new ones to _publications/."""

from __future__ import annotations

import html
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

CENSUS_LIST_URLS = [
    "https://www.census.gov/topics/income-poverty/supplemental-poverty-measure/library/working-papers.html",
    "https://www.census.gov/topics/income-poverty/poverty/library/working-papers.html",
    "https://www.census.gov/topics/income-poverty/income/library/working-papers.html",
]

AUTHOR_NAME = "John Creamer"
MIN_YEAR = 2025  # Only auto-import recent working papers (2025+)
PUBLICATIONS_DIR = Path(__file__).resolve().parent.parent / "_publications"
USER_AGENT = "Mozilla/5.0 (compatible; jcreamer15-site-updater/1.0)"


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def normalize_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def slugify(value: str, max_len: int = 55) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if len(slug) > max_len:
        slug = slug[:max_len].rsplit("-", 1)[0]
    return slug or "working-paper"


def yaml_escape(value: str) -> str:
    return value.replace("'", "''")


def load_existing_publications() -> tuple[set[str], set[str], set[str]]:
    wp_numbers: set[str] = set()
    urls: set[str] = set()
    titles: set[str] = set()

    for md_file in PUBLICATIONS_DIR.glob("*.md"):
        content = md_file.read_text(encoding="utf-8", errors="replace")
        for match in re.findall(r"SEHSD[- ]?WP[- ]?\d{4}[- ]\d+", content, flags=re.IGNORECASE):
            normalized_wp = re.sub(r"[^A-Z0-9]", "", match.upper())
            wp_numbers.add(normalized_wp)
        for url in re.findall(r"https?://[^\s'\"<>)\]]+", content):
            urls.add(url.rstrip("/"))
        title_match = re.search(r'^title:\s*["\']?(.*?)["\']?\s*$', content, flags=re.MULTILINE)
        if title_match:
            titles.add(normalize_text(title_match.group(1)))

    return wp_numbers, urls, titles


def extract_working_paper_links(list_html: str) -> list[str]:
    links: list[str] = []
    pattern = re.compile(r'href="(/library/working-papers/(\d{4})/[^"]+\.html)"')
    for path, year_str in pattern.findall(list_html):
        if int(year_str) >= MIN_YEAR:
            full_url = f"https://www.census.gov{path}"
            if full_url not in links:
                links.append(full_url)
    return links


def parse_working_paper_page(page_url: str, page_html: str) -> dict[str, str] | None:
    author_match = re.search(
        r'<div[^>]*itemprop="author"[^>]*>(.*?)</div>',
        page_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not author_match:
        return None
    authors = html.unescape(re.sub(r"<[^>]+>", "", author_match.group(1))).strip()
    if AUTHOR_NAME.lower() not in authors.lower():
        return None

    title_match = re.search(
        r'<meta[^>]*property="og:title"[^>]*content="([^"]+)"',
        page_html,
        flags=re.IGNORECASE,
    ) or re.search(r"<h1[^>]*>(.*?)</h1>", page_html, flags=re.DOTALL | re.IGNORECASE)
    if not title_match:
        return None
    title = html.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip()
    title = re.sub(r"\s+", " ", title)

    date_match = re.search(
        r'property="article:published_time"[^>]*content="(\d{4}-\d{2}-\d{2})',
        page_html,
        flags=re.IGNORECASE,
    )
    if not date_match:
        return None
    pub_date = date_match.group(1)

    wp_match = re.search(
        r'class="uscb-document-number-text"[^>]*>.*?Working Paper Number:\s*</b>\s*([A-Za-z0-9-]+)',
        page_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    wp_number = wp_match.group(1).strip() if wp_match else Path(page_url).stem.upper()

    desc_match = re.search(
        r'<meta[^>]*name="description"[^>]*content="([^"]*)"',
        page_html,
        flags=re.IGNORECASE,
    )
    excerpt = html.unescape(desc_match.group(1)).strip() if desc_match else ""
    excerpt = re.sub(r"\s+", " ", excerpt)

    pdf_match = re.search(
        r'<a[^>]*class="uscb-list-attachment__title"[^>]*href="([^"]+\.pdf)"',
        page_html,
        flags=re.IGNORECASE,
    )
    pdf_url = pdf_match.group(1).strip() if pdf_match else ""
    if pdf_url.startswith("/"):
        pdf_url = f"https://www.census.gov{pdf_url}"

    return {
        "title": title,
        "authors": authors,
        "date": pub_date,
        "wp_number": wp_number,
        "excerpt": excerpt,
        "page_url": page_url,
        "pdf_url": pdf_url,
    }


def main() -> int:
    existing_wps, existing_urls, existing_titles = load_existing_publications()

    candidate_urls: list[str] = []
    for list_url in CENSUS_LIST_URLS:
        try:
            list_html = fetch_text(list_url)
        except urllib.error.URLError as exc:
            print(f"Warning: failed to fetch {list_url}: {exc}", file=sys.stderr)
            continue
        for url in extract_working_paper_links(list_html):
            if url not in candidate_urls:
                candidate_urls.append(url)

    added = 0
    for url in candidate_urls:
        if url.rstrip("/") in existing_urls:
            continue
        try:
            page_html = fetch_text(url)
        except urllib.error.URLError as exc:
            print(f"Warning: failed to fetch {url}: {exc}", file=sys.stderr)
            continue

        paper = parse_working_paper_page(url, page_html)
        if not paper:
            continue

        norm_wp = re.sub(r"[^A-Z0-9]", "", paper["wp_number"].upper())
        norm_title = normalize_text(paper["title"])
        if (
            norm_wp in existing_wps
            or norm_title in existing_titles
            or (paper["pdf_url"] and paper["pdf_url"].rstrip("/") in existing_urls)
        ):
            continue

        slug = slugify(paper["title"])
        year = paper["date"][:4]
        filename = f"{paper['date']}-{slug}.md"
        target_path = PUBLICATIONS_DIR / filename

        paper_url = paper["pdf_url"] or paper["page_url"]
        wp_display = paper["wp_number"].replace("SEHSD-WP", "SEHSD Working Paper No. ")
        excerpt = paper["excerpt"] or f"U.S. Census Bureau working paper ({paper['wp_number']})."

        links_md = []
        if paper["pdf_url"]:
            links_md.append(f"* PDF: [{paper['wp_number']} (PDF)]({paper['pdf_url']})")
        links_md.append(f"* Census Bureau page: [{paper['wp_number']}]({paper['page_url']})")

        md_content = (
            f"---\n"
            f'title: "{paper["title"].replace(chr(34), chr(92) + chr(34))}"\n'
            f"collection: publications\n"
            f"category: working_papers\n"
            f"permalink: /publication/{year}-{slug}\n"
            f"excerpt: '{yaml_escape(excerpt)}'\n"
            f"date: {paper['date']}\n"
            f"venue: 'U.S. Census Bureau, {yaml_escape(wp_display)}'\n"
            f"paperurl: '{paper_url}'\n"
            f"citation: '{yaml_escape(paper['authors'])}. ({year}). &quot;{yaml_escape(paper['title'])}&quot; <i>U.S. Census Bureau, {yaml_escape(wp_display)}</i>.'\n"
            f"---\n\n"
            f"{excerpt}\n\n"
            + "\n".join(links_md)
            + "\n"
        )

        target_path.write_text(md_content, encoding="utf-8")
        print(f"Added: {target_path.name} ({paper['wp_number']})")
        existing_wps.add(norm_wp)
        existing_titles.add(norm_title)
        added += 1

    print(f"Done. Added {added} new Census working paper(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
