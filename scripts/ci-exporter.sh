#!/usr/bin/env bash
# CI-only end-to-end check of exporter/export-manifest.php against a throwaway WordPress site.
# Expects MariaDB on 127.0.0.1:3306 (see .github/workflows/ci.yml). Never run against a real site.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/.tmp/exporter"
WP_DIR=$(mktemp -d)
OLD=old-shop.example.test
NEW=new-shop.example.test
mkdir -p "$OUT"
wp() { command wp --path="$WP_DIR" --quiet "$@"; }
export_to() { wp eval-file "$ROOT/exporter/export-manifest.php" > "$OUT/$1"; }
expect() {  # expect <exit code> <source> <target>
  set +e; wp-migration-verify compare "$OUT/$2" "$OUT/$3" --json > "$OUT/report-${3%.json}.json"; code=$?; set -e
  wp-migration-verify compare "$OUT/$2" "$OUT/$3" || true
  [ "$code" = "$1" ] || { echo "expected exit $1, got $code"; exit 1; }
}

wp core download --version=latest
wp config create --dbname=wp --dbuser=wp --dbpass=ci-only-wp --dbhost=127.0.0.1:3306 --skip-check
wp core install --url="https://$OLD" --title="Fictional Test Shop" --admin_user=admin \
  --admin_password=ci-only-admin --admin_email=admin@example.test --skip-email
wp plugin install woocommerce --activate

wp post create --post_type=post --post_status=publish --post_title="Opening day" \
  --post_content="<img src=\"https://$OLD/wp-content/uploads/hero.jpg\"> See https://$OLD/shop/"
wp post create --post_type=page --post_status=publish --post_title="About" --post_content="Plain page."
UP=$(wp eval 'echo wp_upload_dir()["basedir"];')
mkdir -p "$UP/2026/11"
printf 'fictional image bytes 1' > "$UP/2026/11/hero.jpg"
printf 'fictional image bytes 2' > "$UP/2026/11/menu.jpg"
wp eval 'foreach (["completed","completed","processing"] as $s) { $o = wc_create_order(); $o->set_status($s); $o->save(); }'

export_to source.json
# Exporter must be read-only: exporting twice yields the same inventory.
export_to source-again.json
expect 0 source.json source-again.json

# Clean migration: rewrite the domain everywhere except GUIDs.
wp search-replace "$OLD" "$NEW" --skip-columns=guid --all-tables
export_to target-match.json
expect 0 source.json target-match.json

# Broken migration: lose a file, leave an old URL behind, drop an order.
rm "$UP/2026/11/menu.jpg"
wp post create --post_type=post --post_status=publish --post_title="Leftover" \
  --post_content="Old link https://$OLD/contact/"
wp eval '$ids = wc_get_orders(["status"=>"processing","return"=>"ids"]); wc_get_order($ids[0])->delete(true);'
export_to target-drift.json
expect 1 source.json target-drift.json

python3 - "$OUT/report-target-drift.json" <<'PY'
import json, sys
checks = {c["id"]: c for c in json.load(open(sys.argv[1]))["checks"]}
assert checks["media"]["missing"] == ["2026/11/menu.jpg"], checks["media"]
assert checks["old_domain_urls"]["status"] == "fail", checks["old_domain_urls"]
assert checks["content_counts"]["status"] == "fail", checks["content_counts"]
assert checks["woocommerce_orders"]["status"] == "fail", checks["woocommerce_orders"]
print("exporter end-to-end: all expected differences detected")
PY
