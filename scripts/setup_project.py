#!/usr/bin/env python3
"""
Project Setup Script: Create GitHub repo, clone, copy starter template
Run: python scripts/setup_project.py "Problem Statement"
"""
import os
import subprocess
import sys
import shutil
import re
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
STARTER_REPO = REPO_ROOT
CLAUDEPRO_ROOT = REPO_ROOT.parent


def slugify(text: str) -> str:
    """Convert problem statement to kebab-case project name"""
    # Remove non-alphanumeric, replace spaces with hyphens
    slug = re.sub(r'[^a-zA-Z0-9\s-]', '', text.lower())
    slug = re.sub(r'\s+', '-', slug.strip())
    slug = re.sub(r'-+', '-', slug)
    return slug[:50].strip('-')


def run_cmd(cmd: str, cwd=None, check=True) -> subprocess.CompletedProcess:
    """Run command and return result"""
    print(f"  $ {cmd}")
    result = subprocess.run(cmd, shell=True, cwd=cwd or CLAUDEPRO_ROOT, capture_output=True, text=True)
    if result.stdout:
        print(f"  {result.stdout.strip()}")
    if result.stderr and check:
        print(f"  [WARN] {result.stderr.strip()}")
    if check and result.returncode != 0:
        raise RuntimeError(f"Command failed: {cmd}")
    return result


def check_gh_auth() -> bool:
    """Check if gh CLI is authenticated"""
    result = run_cmd("gh auth status", check=False)
    return result.returncode == 0


def create_github_repo(project_name: str) -> str:
    """Create GitHub repo and clone it"""
    print(f"\n[SETUP] Creating GitHub repo: {project_name}")

    # Create repo and clone
    result = run_cmd(f"gh repo create {project_name} --public --clone --source=. --remote=origin", check=False)

    if result.returncode != 0:
        # Try without --source
        result = run_cmd(f"gh repo create {project_name} --public --clone", check=False)

    if result.returncode != 0:
        raise RuntimeError(f"Failed to create repo: {result.stderr}")

    repo_path = CLAUDEPRO_ROOT / project_name
    return str(repo_path)


def copy_starter_template(project_path: Path):
    """Copy starter-repo contents to new project folder"""
    print(f"\n[SETUP] Copying starter template to {project_path}")

    # Copy all files from starter-repo
    for item in STARTER_REPO.iterdir():
        if item.name == '.git':
            continue
        if item.name == '__pycache__':
            continue
        if item.name == '.cursorrules':
            continue

        dest = project_path / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)

    print("  [OK] Template copied")


def update_project_configs(project_path: Path, project_name: str, problem_statement: str):
    """Update project-specific configs"""
    print(f"\n[SETUP] Updating project configs for {project_name}")

    # Update README.md
    readme_path = project_path / "README.md"
    if readme_path.exists():
        content = readme_path.read_text()
        content = content.replace("Webhook Relay & Retry Inspector", project_name.replace('-', ' ').title())
        content = content.replace("starter-repo", project_name)
        readme_path.write_text(content)

    # Update render.yaml service name
    render_path = project_path / "render.yaml"
    if render_path.exists():
        content = render_path.read_text()
        content = content.replace("webhook-relay", project_name)
        render_path.write_text(content)

    # Update CLAUDE.md project structure paths
    claude_path = project_path / "CLAUDE.md"
    if claude_path.exists():
        content = claude_path.read_text()
        content = content.replace("starter-repo/", f"{project_name}/")
        claude_path.write_text(content)

    # Initialize git in new project
    run_cmd("git init", cwd=project_path)
    run_cmd("git add -A", cwd=project_path)
    run_cmd(f'git commit -m "chore: initial commit from starter template"', cwd=project_path)

    print("  [OK] Configs updated and git initialized")


def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/setup_project.py \"Problem Statement\"")
        sys.exit(1)

    problem_statement = " ".join(sys.argv[1:])
    project_name = slugify(problem_statement)

    print("=" * 60)
    print(f"[SETUP] Phase -1: Project Setup for '{project_name}'")
    print("=" * 60)
    print(f"Problem: {problem_statement}")
    print(f"Project: {project_name}")
    print(f"Location: {CLAUDEPRO_ROOT / project_name}")

    # Check gh auth
    if not check_gh_auth():
        print("  [ERROR] GitHub CLI not authenticated. Run: gh auth login")
        sys.exit(1)

    # Create GitHub repo and clone
    project_path = Path(create_github_repo(project_name))

    # Copy starter template
    copy_starter_template(project_path)

    # Update configs
    update_project_configs(project_path, project_name, problem_statement)

    print("\n" + "=" * 60)
    print(f"[OK] Project '{project_name}' ready at {project_path}")
    print("=" * 60)
    print("\nNext steps:")
    print(f"  cd {project_path}")
    print("  # Run Phase 0: /architect \"<problem statement>\"")
    print("  # Or run full workflow: /full-run \"<problem statement>\"")


if __name__ == "__main__":
    main()