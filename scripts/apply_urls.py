#!/usr/bin/env python3
#
# python3 -c "from pathlib import Path; from scripts.apply_urls import load_urls; [print(f'{k}: {v}') for k, v in load_urls(Path('URLs.tsv')).items()]"
#

from __future__ import annotations

import csv
import sys
from pathlib import Path


def load_urls(tsv_path: Path) -> dict[str, str]:
    urls: dict[str, str] = {}
    with tsv_path.open('r', encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f, delimiter='\t')
        for row in reader:
            key = row['key'].strip()
            scheme = row['scheme'].strip()
            host = row['host'].strip()
            path = row['path'].strip()
            urls[key] = f'{scheme}://{host}{path}'
    return urls


def replace_placeholders(target_path: Path, urls: dict[str, str]) -> None:
    content = target_path.read_text(encoding='utf-8')
    for key, full_url in urls.items():
        content = content.replace(f'{{{{{key}}}}}', full_url)
    target_path.write_text(content, encoding='utf-8')


def main(argv: list[str]) -> None:
    if len(argv) < 3:
        raise SystemExit('Usage: python apply_urls.py <URLs.tsv> <target_file> [<target_file> ...]')

    tsv_path = Path(argv[1])
    urls = load_urls(tsv_path)

    for target in argv[2:]:
        target_path = Path(target)
        replace_placeholders(target_path, urls)
        print(f'Updated {target_path}')


if __name__ == '__main__':
    main(sys.argv)
