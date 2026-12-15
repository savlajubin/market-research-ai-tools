#!/usr/bin/env python3
"""
Research Vault Manager

Manages research vault entries with YAML frontmatter and Markdown content.
Supports creating, searching, and appending to research files.

Usage:
    # Create new research entry
    python scripts/research_manager.py --create \
      --title "Apple Q4 2023 Analysis" \
      --tags "AAPL,technology,earnings" \
      --content "Analysis content here..."   # or --content-file brief.md

    # Search research vault
    python scripts/research_manager.py --search \
      --tags "AAPL" \
      --from-date 2024-01-01

    # Append to existing research
    python scripts/research_manager.py --append \
      --file research/2024-01-15/apple-q4-analysis.md \
      --content "Update: Stock price reached $185..."

Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import RESEARCH_DIR as _RESEARCH_DIR, ROOT, project_path  # noqa: E402

try:
    import yaml
except ImportError:
    print("Error: pyyaml not installed. Run: pip install pyyaml", file=sys.stderr)
    sys.exit(1)


class ResearchManager:
    """Manages research vault operations"""
    
    RESEARCH_DIR = str(_RESEARCH_DIR)
    
    def __init__(self, research_dir: str = RESEARCH_DIR):
        """
        Initialize research manager
        
        Args:
            research_dir: Directory for research files
        """
        self.research_dir = project_path(research_dir)
        self.research_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.research_dir / "index.json"
    
    def _load_index(self) -> Dict:
        """Load research index"""
        if not self.index_file.exists():
            return {
                "schema_version": "1.0",
                "last_updated": datetime.now().isoformat(),
                "entries": []
            }
        
        try:
            with open(self.index_file, 'r') as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            # Never silently start a fresh index: the next save would
            # overwrite every existing entry.
            print(f"Error: research index unreadable ({self.index_file}): {e}. "
                  "Fix or restore it before writing.", file=sys.stderr)
            sys.exit(4)
    
    def _save_index(self, index: Dict) -> None:
        """Save research index"""
        index['last_updated'] = datetime.now().isoformat()
        tmp = self.index_file.with_suffix(".json.tmp")
        with open(tmp, 'w') as f:
            json.dump(index, f, indent=2)
        os.replace(tmp, self.index_file)  # atomic: no half-written index
    
    def _parse_frontmatter(self, content: str) -> tuple:
        """
        Parse YAML frontmatter from markdown content
        
        Returns:
            tuple: (frontmatter_dict, body_content)
        """
        if not content.startswith('---'):
            return {}, content
        
        parts = content.split('---', 2)
        if len(parts) < 3:
            return {}, content
        
        try:
            frontmatter = yaml.safe_load(parts[1])
            body = parts[2].strip()
            return frontmatter or {}, body
        except:
            return {}, content
    
    def _generate_filename(self, title: str) -> str:
        """Generate safe filename from title"""
        # Convert to lowercase, replace spaces with hyphens
        safe = re.sub(r'[^\w\s-]', '', title.lower())
        safe = re.sub(r'[-\s]+', '-', safe)
        return f"{safe}.md"
    
    def create(
        self,
        title: str,
        tags: List[str],
        content: str,
        category: str = "analysis",
        symbols: Optional[List[str]] = None
    ) -> Dict:
        """
        Create new research entry
        
        Args:
            title: Research title
            tags: List of tags
            content: Markdown content
            category: Category (e.g., "analysis", "recommendation")
            symbols: Optional list of related symbols
        
        Returns:
            dict: Created entry metadata
        """
        now = datetime.now()
        date_str = now.strftime('%Y-%m-%d')
        timestamp = now.isoformat()
        
        # Create dated directory
        date_dir = self.research_dir / date_str
        date_dir.mkdir(parents=True, exist_ok=True)
        
        # Generate filename
        filename = self._generate_filename(title)
        filepath = date_dir / filename
        
        # Handle duplicate filenames
        counter = 1
        while filepath.exists():
            base = filename.rsplit('.', 1)[0]
            filepath = date_dir / f"{base}-{counter}.md"
            counter += 1
        
        # Create frontmatter
        entry_id = f"{date_str}-{filepath.stem}"
        frontmatter = {
            'id': entry_id,
            'title': title,
            'date': date_str,
            'updated': timestamp,
            'tags': tags,
            'author': 'AI Agent',
            'category': category
        }
        
        if symbols:
            frontmatter['symbols'] = symbols
        
        # Write file
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('---\n')
            yaml.dump(frontmatter, f, default_flow_style=False, allow_unicode=True)
            f.write('---\n\n')
            f.write(content)
            f.write('\n')
        
        # Update index
        index = self._load_index()
        index_entry = {
            'id': entry_id,
            'title': title,
            'date': date_str,
            'filepath': str(filepath.relative_to(self.research_dir.parent)),
            'tags': tags,
            'category': category
        }
        if symbols:
            index_entry['symbols'] = symbols
        
        index['entries'].append(index_entry)
        self._save_index(index)
        
        return {
            'id': entry_id,
            'title': title,
            'filepath': str(filepath.relative_to(self.research_dir.parent)),
            'created': timestamp
        }
    
    def search(
        self,
        tags: Optional[List[str]] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        symbols: Optional[List[str]] = None
    ) -> List[Dict]:
        """
        Search research vault
        
        Args:
            tags: Filter by tags (any match)
            from_date: Filter by date (YYYY-MM-DD)
            to_date: Filter by date (YYYY-MM-DD)
            symbols: Filter by symbols
        
        Returns:
            list: Matching entries
        """
        index = self._load_index()
        results = []
        
        for entry in index['entries']:
            # Filter by date
            if from_date and entry['date'] < from_date:
                continue
            if to_date and entry['date'] > to_date:
                continue
            
            # Filter by tags
            if tags:
                entry_tags = set(entry.get('tags', []))
                if not any(tag in entry_tags for tag in tags):
                    continue
            
            # Filter by symbols
            if symbols:
                entry_symbols = set(entry.get('symbols', []))
                if not any(sym in entry_symbols for sym in symbols):
                    continue
            
            results.append(entry)
        
        return results
    
    def append(self, filepath: str, content: str) -> Dict:
        """
        Append content to existing research file
        
        Args:
            filepath: Path to research file
            content: Content to append
        
        Returns:
            dict: Update metadata
        """
        file_path = project_path(filepath)
        
        if not file_path.exists():
            print(f"Error: File not found: {filepath}", file=sys.stderr)
            sys.exit(3)
        
        # Read existing content
        with open(file_path, 'r', encoding='utf-8') as f:
            existing = f.read()
        
        # Parse frontmatter
        frontmatter, body = self._parse_frontmatter(existing)
        
        # Update timestamp
        frontmatter['updated'] = datetime.now().isoformat()
        
        # Append new content
        new_body = body + '\n\n' + content + '\n'
        
        # Write back
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write('---\n')
            yaml.dump(frontmatter, f, default_flow_style=False, allow_unicode=True)
            f.write('---\n\n')
            f.write(new_body)
        
        return {
            'filepath': str(file_path),
            'updated': frontmatter['updated']
        }


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='Research vault manager'
    )
    parser.add_argument(
        '--create',
        action='store_true',
        help='Create new research entry'
    )
    parser.add_argument(
        '--search',
        action='store_true',
        help='Search research vault'
    )
    parser.add_argument(
        '--append',
        action='store_true',
        help='Append to existing research'
    )
    
    # Create arguments
    parser.add_argument('--title', help='Research title')
    parser.add_argument('--tags', help='Comma-separated tags')
    parser.add_argument('--content', help='Markdown content')
    parser.add_argument('--content-file', help='Read Markdown content from this file instead of --content')
    parser.add_argument('--category', default='analysis', help='Category')
    parser.add_argument('--symbols', help='Comma-separated symbols')
    
    # Search arguments
    parser.add_argument('--from-date', help='From date (YYYY-MM-DD)')
    parser.add_argument('--to-date', help='To date (YYYY-MM-DD)')
    
    # Append arguments
    parser.add_argument('--file', help='File path for append')
    
    args = parser.parse_args()
    
    if args.content_file:
        if args.content:
            print("Error: pass --content or --content-file, not both", file=sys.stderr)
            sys.exit(1)
        args.content = Path(args.content_file).expanduser().read_text(encoding='utf-8')

    manager = ResearchManager()

    try:
        if args.create:
            if not args.title or not args.tags or not args.content:
                print("Error: --create requires --title, --tags, and --content", file=sys.stderr)
                sys.exit(1)
            
            tags = [t.strip() for t in args.tags.split(',')]
            symbols = [s.strip() for s in args.symbols.split(',')] if args.symbols else None
            
            result = manager.create(
                title=args.title,
                tags=tags,
                content=args.content,
                category=args.category,
                symbols=symbols
            )
            print(json.dumps(result, indent=2))
        
        elif args.search:
            tags = [t.strip() for t in args.tags.split(',')] if args.tags else None
            symbols = [s.strip() for s in args.symbols.split(',')] if args.symbols else None
            
            results = manager.search(
                tags=tags,
                from_date=args.from_date,
                to_date=args.to_date,
                symbols=symbols
            )
            print(json.dumps(results, indent=2))
        
        elif args.append:
            if not args.file or not args.content:
                print("Error: --append requires --file and --content", file=sys.stderr)
                sys.exit(1)
            
            result = manager.append(args.file, args.content)
            print(json.dumps(result, indent=2))
        
        else:
            print("Error: Must specify --create, --search, or --append", file=sys.stderr)
            sys.exit(1)
        
        return 0
    
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == '__main__':
    sys.exit(main())
