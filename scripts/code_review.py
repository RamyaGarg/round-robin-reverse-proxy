#!/usr/bin/env python3
"""
Code Review & Cleanup Script
Run: python scripts/code_review.py

Removes:
- Dead/unused code
- Unnecessary/risky comments
- Debug print statements (optional)
- Empty lines excess
"""
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent

# Patterns to clean
PATTERNS = [
    # Remove TODO/FIXME/HACK comments that are just noise
    (r'^.*#\s*(TODO|FIXME|HACK|XXX|BUG).*\n', ''),
    # Remove excessive blank lines (more than 2)
    (r'\n{3,}', '\n\n'),
    # Remove trailing whitespace
    (r'[ \t]+\n', '\n'),
    # Remove debug print statements (optional - uncomment to enable)
    # (r'^\s*print\(.*\)\n', ''),
]

# Files to review
TARGET_FILES = [
    "backend/main.py",
    "backend/utils.py",
    "static/index.html",
]

def clean_file(filepath: Path) -> tuple[int, int]:
    """Clean a single file, return (original_lines, cleaned_lines)"""
    content = filepath.read_text(encoding='utf-8')
    original_lines = len(content.splitlines())

    cleaned = content
    for pattern, replacement in PATTERNS:
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.MULTILINE)

    cleaned_lines = len(cleaned.splitlines())

    if original_lines != cleaned_lines:
        filepath.write_text(cleaned, encoding='utf-8')
        print(f"  [OK] Cleaned {filepath.name}: {original_lines} -> {cleaned_lines} lines")
    else:
        print(f"  [-] No changes: {filepath.name}")

    return original_lines, cleaned_lines


def check_security_issues(filepath: Path) -> list[str]:
    """Check for common security issues"""
    issues = []
    content = filepath.read_text(encoding='utf-8')

    # Check for hardcoded secrets
    secret_patterns = [
        (r'(api_key|secret|password|token)\s*=\s*["\'][^"\']{8,}["\']', "Possible hardcoded secret"),
        (r'["\']sk_[a-zA-Z0-9]{20,}["\']', "Possible Stripe secret key"),
        (r'["\']ghp_[a-zA-Z0-9]{36}["\']', "Possible GitHub PAT"),
    ]

    for pattern, msg in secret_patterns:
        if re.search(pattern, content, re.IGNORECASE):
            issues.append(f"  [WARN] {filepath.name}: {msg}")

    # Check for SQL injection risks (raw SQL with f-strings)
    if re.search(r'execute\(f["\'].*\{.*\}.*["\']', content):
        issues.append(f"  [WARN] {filepath.name}: Possible SQL injection (f-string in execute)")

    # Check for eval/exec
    if re.search(r'\b(eval|exec)\s*\(', content):
        issues.append(f"  [WARN] {filepath.name}: Uses eval/exec - security risk")

    return issues


def main():
    print("[CODE REVIEW] Code Review & Cleanup")
    print("=" * 50)

    total_original = 0
    total_cleaned = 0
    all_issues = []

    for rel_path in TARGET_FILES:
        filepath = REPO_ROOT / rel_path
        if filepath.exists():
            orig, cleaned = clean_file(filepath)
            total_original += orig
            total_cleaned += cleaned
            all_issues.extend(check_security_issues(filepath))
        else:
            print(f"  ⚠ Not found: {rel_path}")

    print("\n[SUMMARY] Summary")
    print(f"  Total lines: {total_original} -> {total_cleaned} (removed {total_original - total_cleaned})")

    if all_issues:
        print("\n[WARN] Security Issues Found:")
        for issue in all_issues:
            print(issue)
    else:
        print("\n[OK] No security issues found")

    # Check for common risky patterns in all Python files
    print("\n[SCAN] Scanning all Python files for risky patterns...")
    for py_file in REPO_ROOT.rglob("*.py"):
        if "__pycache__" in str(py_file):
            continue
        issues = check_security_issues(py_file)
        all_issues.extend(issues)

    if all_issues:
        print("\n[WARN] Additional Issues:")
        for issue in all_issues:
            print(issue)
    else:
        print("[OK] All clean")


if __name__ == "__main__":
    main()