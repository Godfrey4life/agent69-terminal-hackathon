"""Package only the reviewed standalone sources into an unpublished ZIP."""

from argparse import ArgumentParser
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


FILES = (
    ".env.example", ".gitignore", "DEMO.md", "README.md", "app.js", "agent69-chart.js", "chart-workspace.js", "chart-workspace.test.cjs", "lightweight-charts-5.2.0.js",
    "lightweight-charts-5.2.0-LICENSE.txt", "lightweight-charts-5.2.0-NOTICE.txt", "export_review.py", "index.html", "journal.py", "paper.py",
    "research.py", "styles.css", "terminal.py", "test_journal.py", "test_paper.py",
    "test_research.py", "test_terminal.py", "market-stats.test.cjs", "token-identities.test.cjs",
)
SAFE_ENV = {
    "SOLANA_RPC_URL": {"https://api.mainnet-beta.solana.com"},
}


def export(destination):
    source = Path(__file__).resolve().parent
    files = {}
    for name in FILES:
        path = source / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular reviewed file: {name}")
        files[name] = path.read_bytes()
    for line in files[".env.example"].decode().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or (value and value not in SAFE_ENV.get(key, set())):
            raise ValueError(f"Unexpected nonempty environment default for {key}")
    with ZipFile(destination, "x", ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    export(parser.parse_args().destination)
