#!/usr/bin/env python3
'''Inline linked Markdown files into the project-root README.md.'''

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit


LINK_RE = re.compile(r'(?<!!)\[([^\]]+)\]\(([^)]+)\)')
FENCE_RE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
HEADING_RE = re.compile(r'^( {0,3})(#{1,6})(\s+.*)$')


@dataclass(frozen=True)
class Section:
    path: Path
    title: str
    anchor: str


def backup_path(project_root: Path) -> Path:
    key = hashlib.sha256(str(project_root).encode()).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / (
        f'{project_root.name}-{key}-README.md'
    )


def slugify(title: str) -> str:
    slug = title.lower()
    slug = re.sub(r'[^\w\s-]', '', slug)
    slug = re.sub(r'[\s_-]+', '-', slug).strip('-')
    return slug or 'section'


def markdown_target(raw_target: str) -> str | None:
    '''Return a Markdown link URL, excluding an optional title.'''
    match = re.match(r'^\s*(?:<([^>]+)>|(\S+))', raw_target)
    if match is None:
        return None
    return match.group(1) or match.group(2)


def shift_headings(markdown: str, levels: int) -> str:
    '''Demote headings without changing heading-like text inside code fences.'''
    result: list[str] = []
    in_fence = False
    fence_char = ''
    fence_length = 0

    for line in markdown.splitlines():
        fence = FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_length = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_length:
                in_fence = False
            result.append(line)
            continue

        if not in_fence:
            heading = HEADING_RE.match(line)
            if heading:
                level = min(len(heading.group(2)) + levels, 6)
                line = (
                    f'{heading.group(1)}'
                    f'{"#" * level}'
                    f'{heading.group(3)}'
                )

        result.append(line)

    return '\n'.join(result)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--restore',
        action='store_true',
        help='Move the saved original README.md back into the project root.',
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    readme = project_root / 'README.md'
    backup = backup_path(project_root)

    if args.restore:
        if not backup.exists():
            raise SystemExit(f'No saved README to restore: {backup}')
        os.replace(backup, readme)
        print(f'Restored {readme}')
        return

    if not backup.exists():
        if not readme.is_file():
            raise SystemExit(f'README not found: {readme}')
        shutil.move(str(readme), str(backup))

    try:
        source = backup.read_text(encoding='utf-8')
        sections: list[Section] = []
        section_by_path: dict[Path, Section] = {}
        used_anchors: set[str] = set()

        def rewrite_links(markdown: str, current_file: Path) -> str:
            output: list[str] = []
            in_fence = False
            fence_char = ''
            fence_length = 0

            for line in markdown.splitlines():
                fence = FENCE_RE.match(line)
                if fence:
                    marker = fence.group(1)
                    if not in_fence:
                        in_fence = True
                        fence_char = marker[0]
                        fence_length = len(marker)
                    elif marker[0] == fence_char and len(marker) >= fence_length:
                        in_fence = False
                    output.append(line)
                    continue

                if in_fence:
                    output.append(line)
                    continue

                def replace_link(match: re.Match[str]) -> str:
                    label, raw_target = match.groups()
                    target = markdown_target(raw_target)
                    if target is None:
                        return match.group(0)

                    parsed = urlsplit(target)
                    if (
                        parsed.scheme
                        or parsed.netloc
                        or not parsed.path.lower().endswith('.md')
                    ):
                        return match.group(0)

                    linked_file = (
                        current_file.parent / unquote(parsed.path)
                    ).resolve()

                    try:
                        linked_file.relative_to(project_root)
                    except ValueError as exc:
                        raise ValueError(
                            f'Markdown link points outside the project: {target}'
                        ) from exc

                    section = section_by_path.get(linked_file)
                    if section is None:
                        title = label.strip()
                        base_anchor = slugify(title)
                        anchor = base_anchor
                        suffix = 2

                        while anchor in used_anchors:
                            anchor = f'{base_anchor}-{suffix}'
                            suffix += 1

                        used_anchors.add(anchor)
                        section = Section(linked_file, title, anchor)
                        section_by_path[linked_file] = section
                        sections.append(section)

                    return f'[{label}](#{section.anchor})'

                output.append(LINK_RE.sub(replace_link, line))

            return '\n'.join(output)

        # Rewrite links in the saved contents of the checked-out README.
        generated = rewrite_links(source, readme)

        # Process newly discovered links too, including links inside embedded files.
        index = 0
        while index < len(sections):
            section = sections[index]
            if not section.path.is_file():
                raise FileNotFoundError(
                    f'Linked Markdown file not found: {section.path}'
                )

            document = section.path.read_text(encoding='utf-8')
            document = rewrite_links(document, section.path)
            document = shift_headings(document, levels=2)

            generated += f'\n\n## {section.title}\n\n{document}\n'
            index += 1

        readme.write_text(generated.rstrip() + '\n', encoding='utf-8')
        print(f'Generated {readme}')
        print(
            'Restore the original with: '
            'python scripts/inline_readme.py --restore'
        )

    except Exception:
        if backup.exists() and not readme.exists():
            os.replace(backup, readme)
        raise


if __name__ == '__main__':
    main()
