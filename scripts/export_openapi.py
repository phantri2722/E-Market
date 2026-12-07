import argparse
from pathlib import Path

import yaml

from backend.app.main import app as public_app
from backend.discovery.search.main import app as search_app

SPEC_DIR = Path(__file__).resolve().parents[1] / "docs" / "e-market"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the public and internal FastAPI specifications")
    parser.add_argument("--check", action="store_true", help="Check whether the YAML is current")
    args = parser.parse_args()
    outdated = False
    for filename, app in (("openapi.yaml", public_app), ("openapi-search.yaml", search_app)):
        path = SPEC_DIR / filename
        schema = yaml.safe_dump(app.openapi(), sort_keys=False, allow_unicode=True)
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != schema:
                print(f"{filename} is out of date. Run: uv run --locked python -m scripts.export_openapi")
                outdated = True
            else:
                print(f"{filename} matches the API.")
        else:
            path.write_text(schema, encoding="utf-8", newline="\n")
            print(f"Updated {path}")
    return int(outdated)


if __name__ == "__main__":
    raise SystemExit(main())
