"""Copy the local Affiliate draft into HaizFlow dev's private preview folder.

Requires the Affiliate Docker service to be running. The script opens SQLite
read-only and uses the publisher's serializer, never its GitHub client.
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from haizflow.services import tiktok_shop as shop


EXPORT_DRAFT = """
import { DatabaseSync } from 'node:sqlite';
import { desktopFiles } from './src/github-publisher.mjs';
const db = new DatabaseSync('/data/affiliate.sqlite', { readOnly: true });
try {
  db.exec('BEGIN');
  const draft = db.prepare('SELECT revision, data FROM draft WHERE singleton=1').get();
  const image = db.prepare('SELECT data FROM images WHERE name=?');
  const files = desktopFiles(JSON.parse(draft.data), name => {
    const row = image.get(name);
    return row ? Buffer.from(row.data) : null;
  });
  console.log(JSON.stringify({ revision: draft.revision, files }));
} finally {
  db.close();
}
"""


def copy_preview(container: str) -> None:
    inspect = subprocess.run(
        ["docker", "inspect", "--type", "container", "--format",
         '{{index .Config.Labels "com.docker.compose.project"}}/{{index .Config.Labels "com.docker.compose.service"}}',
         container], capture_output=True, timeout=10,
    )
    if inspect.returncode or inspect.stdout.strip() != b"haizflow-affiliate/admin":
        raise SystemExit("Could not find the HaizFlow Affiliate admin container.")
    run = subprocess.run(
        ["docker", "exec", "-i", container, "node", "--input-type=module", "-"],
        input=EXPORT_DRAFT.encode("utf-8"), capture_output=True, timeout=20,
    )
    if run.returncode:
        raise SystemExit("Could not read or validate the saved draft. Check the Affiliate Docker service and the draft images.")
    payload = json.loads(run.stdout)
    files = {row["path"]: base64.b64decode(row["contents"], validate=True) for row in payload["files"]}
    feeds = {}
    for name, directory, video in (
        ("tiktok-shop.json", False, False), ("tiktok-products.json", True, False),
        ("tiktok-shop-v3.json", False, True), ("tiktok-products-v3.json", True, True),
    ):
        raw = files["catalog/" + name]
        feeds[name] = (shop.parse_catalog(raw, directory=directory, video_links=video), raw)

    offer = feeds["tiktok-shop-v3.json"][0]
    directory_data = feeds["tiktok-products-v3.json"][0]
    images = {}
    for row in directory_data["products"]:
        name = row["image"]
        if name and name not in images:
            data = files["catalog/media/" + name]
            shop.thumbnail(data)  # validate decoding before replacing either preview file
            images[name] = data

    destination = ROOT / "build" / "tiktok-shop-local"  # ignored; never a publication target
    for name, data in images.items():
        shop.atomic_write(destination / "media" / name, data)
    for name in ("tiktok-products-v3.json", "tiktok-shop-v3.json"):
        shop.atomic_write(destination / name, feeds[name][1])
    for label, catalog in (("Startup", offer), ("Products", directory_data)):
        rows = catalog["products"]
        print(f"{label}: {len(rows)} items, {sum(bool(row.get('video_url')) for row in rows)} with video")
    print(f"Local dev preview now uses saved draft #{payload['revision']}. Restart dev to see it. Nothing was published.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", default="haizflow-affiliate-admin-1")
    copy_preview(parser.parse_args().container)
