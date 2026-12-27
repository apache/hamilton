# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Inventory the Vite output, then generate or verify its third-party attributions."""

import argparse
import difflib
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile

UI = Path(__file__).resolve().parent
INVENTORY = UI / "bundle-licenses.json"
ATTRIBUTIONS = "THIRD-PARTY-LICENSES.txt"
WHEEL_PREFIX = "hamilton_ui/build/"


def package_path(source: str) -> tuple[str, str]:
    """Keep the complete npm install path, including scoped and nested dependencies."""
    path = source[source.index("node_modules/") :]
    parts = path.split("/")
    if any(part in {"", ".", ".."} or "\\" in part for part in parts):
        raise ValueError(f"Invalid npm source path: {source}")
    start = len(parts) - parts[::-1].index("node_modules")
    end = start + (2 if parts[start].startswith("@") else 1)
    return "/".join(parts[:end]), "/".join(parts[end:])


def bundle_inputs(files: dict[str, bytes]) -> tuple[set[str], set[str], dict[str, str]]:
    """Collect every mapped JS module, imported stylesheet and static asset."""
    if "css-inputs.json" not in files or not any(name.endswith(".css") for name in files):
        raise ValueError("Missing compiled CSS or CSS inputs. Run npm run build first.")
    sources = set(json.loads(files["css-inputs.json"]))
    assets = {}
    if not any(name.endswith(".js.map") for name in files):
        raise ValueError("No JavaScript source maps. Run npm run build first.")
    for name, data in files.items():
        if name.endswith(".js.map"):
            if name[:-4] not in files:
                raise ValueError(f"Orphan source map: {name}")
            source_map = json.loads(data)
            if any(source_map.get("sourcesContent") or []):
                raise ValueError(f"Embedded source content in {name}")
            sources.update(source_map["sources"])
        elif name.endswith((".js", ".mjs", ".cjs")):
            # Vite injects its dynamic import helper without a mapped module.
            if b"vite:preloadError" in data:
                sources.add("node_modules/vite")
            if re.fullmatch(r"assets/rolldown-runtime-[\w-]+\.js", name):
                # The generated runtime has no source map.
                sources.add("node_modules/rolldown")
            elif name + ".map" not in files:
                raise ValueError(f"Missing source map for {name}")
        elif name not in (ATTRIBUTIONS, "index.html", "css-inputs.json") and not name.endswith(
            ".css"
        ):
            assets[name] = hashlib.sha256(data).hexdigest()

    packages = set()
    icons = set()
    for source in sources:
        if "node_modules/" in source:
            path, relative = package_path(source)
            packages.add(path)
            if path.endswith("/react-icons") and not relative.startswith("lib/"):
                icons.add(relative.split("/")[0])
    return packages, icons, assets


def package_license(directory: Path) -> tuple[str, str, str]:
    package = json.loads((directory / "package.json").read_bytes())
    key = f"{package['name']}@{package['version']}"
    license_id = package.get("license")
    # This release includes the Apache license and additional MIT attributions.
    if key == "posthog-js@1.386.8" and license_id == "SEE LICENSE IN LICENSE":
        license_id = "Apache-2.0 AND MIT"
    elif license_id not in ("MIT", "Apache-2.0", "ISC", "BSD-3-Clause"):
        raise ValueError(f"Review license for {key}: {license_id}")
    texts = [
        file.read_text().strip()
        for file in sorted(directory.iterdir())
        if file.is_file() and file.name.upper().split(".")[0] in ("LICENSE", "LICENCE", "COPYING")
    ]
    if key == "@uiw/react-json-view@2.0.0-alpha.41" and not texts:
        # https://github.com/uiwjs/react-json-view/blob/main/LICENSE
        texts.append((UI / "uiw-license.txt").read_text().strip())
    if package["name"] == "vite":
        # Only the core preload helper ships, not Vite's build-time dependencies.
        core, marker, _ = (
            (directory / "LICENSE.md").read_text().partition("# Licenses of bundled dependencies")
        )
        if not marker:
            raise ValueError(f"Review core license for {key}")
        texts = [core.strip()]
    if not any(texts):
        raise ValueError(f"Missing license text for {key}")
    for file in sorted(directory.iterdir()):
        if file.is_file() and file.name.upper().split(".")[0] == "NOTICE":
            texts.append("NOTICE\n" + file.read_text().strip())
    return key, license_id, "\n\n".join(texts)


def render(files: dict[str, bytes]) -> tuple[str, bytes]:
    packages, icons, assets = bundle_inputs(files)
    sections = ["Third-party components in the Apache Hamilton UI bundle"]
    inventory = {}
    for path in sorted(packages):
        key, license_id, body = package_license(UI / path)
        inventory[key] = license_id
        sections.append(f"{key} ({license_id})\n{body}")
    icon_licenses = {}
    if icons:
        # Parse the installed data as JSON without executing package code.
        text = (UI / "node_modules/react-icons/lib/iconsManifest.js").read_text()
        manifest = {
            entry["id"]: entry for entry in json.loads(text.partition("=")[2].strip().rstrip(";"))
        }
        for family in sorted(icons):
            entry = manifest[family]
            if entry.get("license") not in {
                "MIT",
                "Apache License Version 2.0",
                "CC0 1.0 Universal",
                "CC BY 4.0 License",
                "CC BY 4.0",
            } or not entry.get("licenseUrl"):
                raise ValueError(f"Review attribution for react-icons/{family}")
            icon_licenses[family] = f"{entry['name']} ({entry['license']})"
            credit = f"{icon_licenses[family]}\n{entry['projectUrl']}\n{entry['licenseUrl']}"
            if entry["license"] == "MIT":
                notice = UI / "icon-licenses" / f"{family}.txt"
                text = notice.read_text().strip() if notice.is_file() else ""
                if not text:
                    raise ValueError(f"Missing MIT notice for react-icons/{family}")
                credit += "\n" + text
            elif entry["license"].startswith("CC BY"):
                creator = {"fa": "Fonticons, Inc.", "vsc": "Microsoft"}.get(family)
                if not creator:
                    raise ValueError(f"Review attribution for react-icons/{family}")
                credit += (
                    f"\nIcons by {creator}, converted from SVG to React components by React Icons."
                )
            sections.append(credit)
    report = ("\n\n".join(sections) + "\n").encode()
    data = {
        "packages": inventory,
        "iconFamilies": icon_licenses,
        "assets": assets,
        "attributionSha256": hashlib.sha256(report).hexdigest(),
    }
    return json.dumps(data, indent=2, sort_keys=True) + "\n", report


def verify(files: dict[str, bytes], inventory: str, report: bytes) -> None:
    expected = INVENTORY.read_text()
    if expected != inventory:
        diff = difflib.unified_diff(
            expected.splitlines(keepends=True),
            inventory.splitlines(keepends=True),
            fromfile=INVENTORY.name,
            tofile="built bundle",
            n=1,
        )
        raise ValueError(
            "Bundle inventory changed. Review before running npm run licenses -- --update.\n"
            + "".join(diff)
        )
    if files.get(ATTRIBUTIONS) != report:
        raise ValueError(f"Missing or stale {ATTRIBUTIONS}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--wheel", type=Path, help="Verify the shipped UI using its own source maps")
    mode.add_argument("--update", action="store_true", help="Regenerate the inventory for review")
    args = parser.parse_args()
    build = UI / "build"
    if args.wheel:
        with ZipFile(args.wheel) as wheel:
            files = {
                name.removeprefix(WHEEL_PREFIX): wheel.read(name)
                for name in wheel.namelist()
                if name.startswith(WHEEL_PREFIX) and not name.endswith("/")
            }
    else:
        files = {
            p.relative_to(build).as_posix(): p.read_bytes() for p in build.rglob("*") if p.is_file()
        }
    inventory, report = render(files)
    if args.update:
        INVENTORY.write_text(inventory)
    if not args.wheel:
        files[ATTRIBUTIONS] = report
    verify(files, inventory, report)
    if not args.wheel:
        (build / ATTRIBUTIONS).write_bytes(report)
    print("Verified frontend third-party license inventory.")


if __name__ == "__main__":
    main()
