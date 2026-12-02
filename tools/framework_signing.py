"""Give exported frameworks their final bundle identity before Xcode signs them on copy."""

import plistlib
import subprocess
from pathlib import Path


def bundle_identifier(framework: Path) -> str:
    # Read the finished bundle, not the dylib name or the enclosing app's build setting.
    properties = plistlib.loads((framework / "Info.plist").read_bytes())
    identifier = properties.get("CFBundleIdentifier")
    if not isinstance(identifier, str) or not identifier or "$" in identifier:
        raise ValueError(f"{framework}: missing or unresolved CFBundleIdentifier")
    executable = properties.get("CFBundleExecutable")
    if not isinstance(executable, str) or not (framework / executable).is_file():
        raise ValueError(f"{framework}: missing CFBundleExecutable")
    return identifier


def frameworks(root: Path) -> list[Path]:
    # If a bundle contains another framework, sign the inner bundle first.
    return sorted(root.rglob("*.framework"), key=lambda path: (-len(path.parts), str(path)))


def signature_problems(framework: Path) -> list[str]:
    identifier = bundle_identifier(framework)
    display = subprocess.run(
        ["codesign", "--display", "--verbose=4", "--all-architectures", str(framework)],
        capture_output=True, text=True,
    )
    identifiers = [line.removeprefix("Identifier=") for line in display.stderr.splitlines()
                   if line.startswith("Identifier=")]
    problems = []
    if display.returncode or not identifiers:
        problems.append(f"{framework}: cannot read framework signing identifier: {display.stderr.strip()}")
    elif any(value != identifier for value in identifiers):
        problems.append(f"{framework}: signing identifiers {identifiers!r} do not match CFBundleIdentifier {identifier!r}")
    verify = subprocess.run(
        ["codesign", "--verify", "--strict", "--all-architectures", str(framework)], capture_output=True, text=True,
    )
    if verify.returncode:
        problems.append(f"{framework}: invalid framework signature: {verify.stderr.strip()}")
    return problems


def sign_frameworks(root: Path) -> None:
    for framework in frameworks(root):
        identifier = bundle_identifier(framework)
        # This is a staging signature. Xcode chooses the existing development/distribution identity
        # on copy, preserving this corrected identifier. Never preserve the old identifier here:
        # LibraryBuilder can have signed the bare executable before Info.plist existed.
        subprocess.run(
            ["codesign", "--force", "--sign", "-", "--identifier", identifier,
             "--preserve-metadata=entitlements,flags", "--generate-entitlement-der", str(framework)],
            check=True, capture_output=True, text=True,
        )
        problems = signature_problems(framework)
        if problems:
            raise ValueError("\n".join(problems))
