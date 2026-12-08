#!/usr/bin/env python3
"""Fingerprint plugin patch manager for Electron.

Keeps all anti-detect / fingerprint C++ patches completely decoupled from
Electron's upstream patches/ directory so upgrading Electron branches stays
minimal and conflict-free.

Usage (from gclient workspace root, where src/ and src/electron/ live):
  python3 src/electron/plugins/fingerprint/apply.py apply [--threeway] [--reset]
  python3 src/electron/plugins/fingerprint/apply.py reset
  python3 src/electron/plugins/fingerprint/apply.py export
  python3 src/electron/plugins/fingerprint/apply.py check
  python3 src/electron/plugins/fingerprint/apply.py apply-electron [--repo src/electron]
"""

import argparse
import json
import os
import subprocess
import sys
import warnings

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
ELECTRON_DIR = os.path.abspath(os.path.join(PLUGIN_DIR, "..", ".."))
SCRIPT_DIR = os.path.join(ELECTRON_DIR, "script")
sys.path.insert(0, SCRIPT_DIR)

from lib import git as electron_git  # noqa: E402
from lib.patches import patch_from_dir  # noqa: E402

DEFAULT_CONFIG = os.path.join(PLUGIN_DIR, "patches", "config.json")
ELECTRON_PATCHES_DIR = os.path.join(PLUGIN_DIR, "patches", "electron")
THREEWAY_ENV = "ELECTRON_USE_THREE_WAY_MERGE_FOR_PATCHES" in os.environ
DISABLE_ENV = os.environ.get("ELECTRON_DISABLE_FINGERPRINT_PLUGIN", "")


def plugin_base_ref(target_name):
  return f"refs/patches/plugin-fingerprint-{target_name}-base"


def ref_exists(repo, ref):
  res = subprocess.run(
    ["git", "-C", repo, "rev-parse", "--verify", "--quiet", ref],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
  )
  return res.returncode == 0


def already_applied(repo, patch_dir):
  marker = f"Patch-Dir: {patch_dir}"
  res = subprocess.run(
    ["git", "-C", repo, "log", "-n", "40", "--grep", marker, "--format=%H"],
    capture_output=True,
    text=True,
  )
  return res.returncode == 0 and bool(res.stdout.strip())


def resolve_path(root, rel_path):
  if os.path.isabs(rel_path):
    return rel_path
  return os.path.normpath(os.path.join(root, rel_path))


def load_config(config_path):
  with open(config_path, "r", encoding="utf-8") as f:
    return json.load(f)


def cmd_apply(args):
  if DISABLE_ENV in ("1", "true", "TRUE", "yes"):
    print("[fingerprint-plugin] Skipped because ELECTRON_DISABLE_FINGERPRINT_PLUGIN is set.")
    return 0

  targets = load_config(args.config)
  threeway = args.threeway or THREEWAY_ENV

  for target in targets:
    name = target["name"]
    repo = resolve_path(args.root, target["repo"])
    patch_dir = resolve_path(args.root, target["patch_dir"])
    base_ref = plugin_base_ref(name)

    if not os.path.exists(os.path.join(repo, ".git")):
      warnings.warn(f"[fingerprint-plugin] repo not found, skipping: {repo}")
      continue

    if args.reset and ref_exists(repo, base_ref):
      print(f"[fingerprint-plugin] Resetting {repo} to {base_ref}...")
      subprocess.run(["git", "-C", repo, "reset", "--hard", base_ref], check=True)
    elif already_applied(repo, patch_dir):
      print(f"[fingerprint-plugin] Patches from {patch_dir} already applied in {repo}; skipping.")
      continue

    # Record our own plugin base ref without overwriting Electron's UPSTREAM_HEAD.
    electron_git.update_ref(repo=repo, ref=base_ref, newvalue="HEAD")

    print(f"[fingerprint-plugin] Applying {name} patches from {patch_dir} -> {repo}")
    electron_git.am(
      repo=repo,
      patch_data=patch_from_dir(patch_dir),
      threeway=threeway,
      committer_name="Electron Fingerprint Plugin",
      committer_email="fingerprint-plugin@electron",
    )

  print("[fingerprint-plugin] All plugin patches applied successfully.")
  return 0


def cmd_reset(args):
  targets = load_config(args.config)
  for target in targets:
    name = target["name"]
    repo = resolve_path(args.root, target["repo"])
    base_ref = plugin_base_ref(name)
    if not os.path.exists(os.path.join(repo, ".git")):
      continue
    if not ref_exists(repo, base_ref):
      print(f"[fingerprint-plugin] No base ref {base_ref} in {repo}; nothing to reset.")
      continue
    print(f"[fingerprint-plugin] Resetting {repo} back to {base_ref}")
    subprocess.run(["git", "-C", repo, "reset", "--hard", base_ref], check=True)
    subprocess.run(["git", "-C", repo, "update-ref", "-d", base_ref], check=True)
  return 0


def cmd_export(args):
  targets = load_config(args.config)
  for target in targets:
    name = target["name"]
    repo = resolve_path(args.root, target["repo"])
    patch_dir = resolve_path(args.root, target["patch_dir"])
    base_ref = plugin_base_ref(name)
    if not os.path.exists(os.path.join(repo, ".git")):
      warnings.warn(f"[fingerprint-plugin] repo not found, skipping export: {repo}")
      continue
    if not ref_exists(repo, base_ref):
      raise RuntimeError(
        f"Missing ref {base_ref} in {repo}. Run `apply.py apply` before exporting."
      )
    base_sha = subprocess.check_output(
      ["git", "-C", repo, "rev-parse", base_ref], text=True
    ).strip()
    print(f"[fingerprint-plugin] Exporting {name} patches from {base_sha[:8]}..HEAD -> {patch_dir}")
    electron_git.export_patches(
      repo=repo,
      out_dir=patch_dir,
      patch_range=f"{base_sha}..HEAD",
      dry_run=args.dry_run,
    )
  return 0


def cmd_apply_electron(args):
  repo = os.path.abspath(args.repo)
  if not os.path.exists(os.path.join(repo, ".git")):
    raise RuntimeError(f"Electron git repo not found at: {repo}")
  with open(os.path.join(ELECTRON_PATCHES_DIR, ".patches"), encoding="utf-8") as f:
    patches = [line.strip() for line in f if line.strip()]
  for pname in patches:
    ppath = os.path.join(ELECTRON_PATCHES_DIR, pname)
    check_cmd = ["git", "-C", repo, "apply", "--reverse", "--check", ppath]
    if subprocess.run(check_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
      print(f"[fingerprint-plugin] Electron patch already present: {pname}")
      continue
    apply_cmd = ["git", "-C", repo, "apply"]
    if args.threeway:
      apply_cmd.append("--3way")
    apply_cmd.append(ppath)
    print(f"[fingerprint-plugin] Applying Electron patch: {pname}")
    subprocess.run(apply_cmd, check=True)
  return 0


def validate_patch_dir(pdir, forbidden_prefixes=()):
  errors = []
  manifest = os.path.join(pdir, ".patches")
  if not os.path.exists(manifest):
    return [f"Missing manifest: {manifest}"]

  with open(manifest, "r", encoding="utf-8") as f:
    listed = [l.strip() for l in f if l.strip()]

  actual = sorted(fn for fn in os.listdir(pdir) if fn.endswith(".patch"))
  if sorted(listed) != actual:
    missing = set(listed) - set(actual)
    unlisted = set(actual) - set(listed)
    if missing:
      errors.append(f"{pdir}: listed in .patches but missing on disk: {sorted(missing)}")
    if unlisted:
      errors.append(f"{pdir}: present on disk but not in .patches: {sorted(unlisted)}")

  for pname in listed:
    ppath = os.path.join(pdir, pname)
    if not os.path.exists(ppath):
      continue
    with open(ppath, "r", encoding="utf-8") as f:
      content = f.read()
    lines = content.splitlines()
    if not lines or not lines[0].startswith("From "):
      errors.append(f"{ppath}: missing mbox 'From ' header (required by git am)")
    if not any(l.startswith("Subject: ") for l in lines[:10]):
      errors.append(f"{ppath}: missing 'Subject:' header")
    if not any(l.startswith("diff --git ") for l in lines):
      errors.append(f"{ppath}: missing 'diff --git' body")
    for prefix in forbidden_prefixes:
      for l in lines:
        if l.startswith("+++ b/") and l[6:].startswith(prefix):
          errors.append(f"{ppath}: unexpected target path '{l[6:]}' (forbidden prefix '{prefix}')")

  return errors


def cmd_check(args):
  all_errors = []
  patches_root = os.path.join(PLUGIN_DIR, "patches")
  all_errors += validate_patch_dir(
    os.path.join(patches_root, "chromium"),
    forbidden_prefixes=("chrome/", "v8/"),
  )
  all_errors += validate_patch_dir(
    os.path.join(patches_root, "v8"),
    forbidden_prefixes=("v8/",),
  )
  all_errors += validate_patch_dir(os.path.join(patches_root, "electron"))

  if all_errors:
    for err in all_errors:
      print(f"[ERROR] {err}", file=sys.stderr)
    return 1

  print("[fingerprint-plugin] Static patch verification passed (chromium, v8, electron).")
  return 0


def build_parser():
  parser = argparse.ArgumentParser(description="Electron fingerprint plugin patch manager")
  sub = parser.add_subparsers(dest="command", required=True)

  p_apply = sub.add_parser("apply", help="Apply plugin patches to Chromium and V8")
  p_apply.add_argument("--root", default=".", help="gclient workspace root (parent of src/)")
  p_apply.add_argument("--config", default=DEFAULT_CONFIG, help="Plugin patch config JSON")
  p_apply.add_argument("--threeway", action="store_true", help="Enable git am --3way")
  p_apply.add_argument("--reset", action="store_true", help="Reset to plugin base ref before applying")
  p_apply.set_defaults(func=cmd_apply)

  p_reset = sub.add_parser("reset", help="Unapply plugin patches from Chromium and V8")
  p_reset.add_argument("--root", default=".", help="gclient workspace root")
  p_reset.add_argument("--config", default=DEFAULT_CONFIG, help="Plugin patch config JSON")
  p_reset.set_defaults(func=cmd_reset)

  p_export = sub.add_parser("export", help="Re-export plugin patches after resolving conflicts")
  p_export.add_argument("--root", default=".", help="gclient workspace root")
  p_export.add_argument("--config", default=DEFAULT_CONFIG, help="Plugin patch config JSON")
  p_export.add_argument("--dry-run", action="store_true", help="Verify exported patches match disk")
  p_export.set_defaults(func=cmd_export)

  p_check = sub.add_parser("check", help="Validate patch manifests and mbox formatting")
  p_check.set_defaults(func=cmd_check)

  p_el = sub.add_parser("apply-electron", help="Replay minimal Electron integration patches on a fresh branch")
  p_el.add_argument("--repo", default=ELECTRON_DIR, help="Path to Electron git checkout")
  p_el.add_argument("--threeway", action="store_true", help="Enable git apply --3way")
  p_el.set_defaults(func=cmd_apply_electron)

  return parser


def main():
  parser = build_parser()
  args = parser.parse_args()
  sys.exit(args.func(args))


if __name__ == "__main__":
  main()
