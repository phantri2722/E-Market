import argparse
from pathlib import Path

import yaml

from backend.app.main import app

SPEC_PATH = Path(__file__).resolve().parents[1] / "docs" / "e-market" / "openapi.yaml"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the public FastAPI OpenAPI specification")
    parser.add_argument("--check", action="store_true", help="Check whether the YAML is current")
    args = parser.parse_args()
    schema = yaml.safe_dump(app.openapi(), sort_keys=False, allow_unicode=True)

    if args.check:
        if not SPEC_PATH.is_file() or SPEC_PATH.read_text(encoding="utf-8") != schema:
            print("openapi.yaml is out of date. Run: uv run --locked python -m scripts.export_openapi")
            return 1
        print("openapi.yaml matches the public API.")
        return 0

    SPEC_PATH.write_text(schema, encoding="utf-8", newline="\n")
    print(f"Updated {SPEC_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
