#!/usr/bin/env bash
# shellcheck disable=SC2016  # PHP snippets for wp eval are single-quoted on purpose
# Real migration between two WordPress containers, three ways, and what the tool says about each.
#
#   clean  wp db export | import, uploads copied, `wp search-replace` (serialization-aware)
#   naive  the same dump rewritten with `sed s/old/new/g` (changes string lengths inside
#          serialized PHP), then imported
#   drift  the clean migration, then the mistakes incomplete migrations make (lab/drift.php)
#
# Needs Docker Compose; runs in GitHub Actions (.github/workflows/ci.yml, job "migration-lab").
# Writes manifests, dumps, reports and logs to .tmp/lab/. Never point this at a real site.
set -euo pipefail

LAB=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$LAB/.." && pwd)
OUT="$ROOT/.tmp/lab"
OLD_HOST=old-shop.example.test
NEW_HOST=www.new-shop.example.test      # 4 bytes longer: every serialized URL length changes
OLD="http://$OLD_HOST"
NEW="http://$NEW_HOST"
ROUTES=(--connect-to "$OLD_HOST:80:127.0.0.1:10380" --connect-to "$NEW_HOST:80:127.0.0.1:10381")

rm -rf "$OUT" && mkdir -p "$OUT" && chmod 777 "$OUT"
cd "$LAB"
dc() { docker compose "$@"; }
old() { dc run --rm -T cli-old "$@"; }
new() { dc run --rm -T cli-new "$@"; }
step() { printf '\n== %s\n' "$*"; }
# expect <code> <report basename> <wp-migration-verify args...>: write json, html and text, check exit code
expect() {
  local want=$1 name=$2 code=0; shift 2
  wp-migration-verify "$@" --format json > "$OUT/$name.json" || code=$?
  wp-migration-verify "$@" --format html > "$OUT/$name.html" || true
  wp-migration-verify "$@" > "$OUT/$name.txt" 2>&1 || true
  cat "$OUT/$name.txt"
  if [ "$code" != "$want" ]; then echo "FAILED: $name expected exit $want, got $code"; exit 1; fi
  echo "ok: $name exit $code"
}
copy_files() {  # wp-content and .htaccess from the old site's volume to the new site's volume
  docker run --rm -v wp-migration-verify_old-html:/from:ro -v wp-migration-verify_new-html:/to alpine:3.20 \
    sh -c 'rm -rf /to/wp-content && cp -a /from/wp-content /to/wp-content && cp -a /from/.htaccess /to/.htaccess'
}
import_new() {  # import a dump into the new site's empty database
  new wp db reset --yes --quiet
  new wp db import "/out/$1" --quiet
}
timed() {  # timed <label> <command...>: run and record wall time in timings.tsv
  local t0 t1; t0=$(date +%s.%N); "${@:2}"; t1=$(date +%s.%N)
  awk -v l="$1" -v a="$t0" -v b="$t1" 'BEGIN { printf "%s\t%.2f\n", l, b - a }' >> "$OUT/timings.tsv"
}

step "start two sites (separate MariaDB servers)"
dc pull --quiet
dc up -d wp-old wp-new
for svc in wp-old wp-new; do
  for _ in $(seq 60); do dc exec -T "$svc" test -f /var/www/html/wp-config.php && break; sleep 2; done
done

step "seed the old site"
old wp core install --url="$OLD" --title="Juniper Lane Bakery (fictional)" --admin_user=labadmin \
  --admin_password=lab-only-admin --admin_email=labadmin@example.test --skip-email
old wp rewrite structure '/%postname%/' --quiet
old wp plugin install woocommerce --activate --quiet
old wp eval 'WC_Install::install(); echo "WooCommerce tables installed\n";'
old wp eval-file /lab/seed.php
old wp eval 'echo wp_json_encode(["wordpress"=>get_bloginfo("version"),"woocommerce"=>WC_VERSION,"php"=>PHP_VERSION,"db"=>$GLOBALS["wpdb"]->db_server_info()]);' > "$OUT/versions.json"
cat "$OUT/versions.json"

step "export the source: manifest twice (read-only check) and a SQL dump"
timed export-source old wp eval-file /exporter/export-manifest.php "old-host=$OLD_HOST" > "$OUT/source.json"
old wp eval-file /exporter/export-manifest.php "old-host=$OLD_HOST" > "$OUT/source-again.json"
old wp db export /out/source.sql --quiet
expect 0 source-vs-source compare "$OUT/source.json" "$OUT/source-again.json"
expect 0 scan-source-dump scan-dump "$OUT/source.sql" --old-domain "$NEW_HOST"

step "migration 1: clean (wp search-replace)"
copy_files
import_new source.sql
new wp search-replace "$OLD_HOST" "$NEW_HOST" --all-tables-with-prefix --skip-columns=guid --report-changed-only \
  | tee "$OUT/search-replace-clean.txt"
timed export-clean new wp eval-file /exporter/export-manifest.php "old-host=$OLD_HOST" > "$OUT/target-clean.json"
new wp db export /out/target-clean.sql --quiet
expect 0 compare-clean compare "$OUT/source.json" "$OUT/target-clean.json"
expect 0 scan-clean-dump scan-dump "$OUT/target-clean.sql" --old-domain "$OLD_HOST"
expect 0 crawl-clean crawl "$OLD" "$NEW" "${ROUTES[@]}" --paths "$LAB/paths.txt" --sample 40

step "migration 2: naive sed on the dump"
sed "s/$OLD_HOST/$NEW_HOST/g" "$OUT/source.sql" > "$OUT/naive.sql"
timed scan-naive-dump expect 1 scan-naive-dump scan-dump "$OUT/naive.sql" --old-domain "$OLD_HOST"
import_new naive.sql
# What WordPress itself now returns for the options the sed run touched.
new wp eval '$o=[];foreach(["wpmv_demo_settings","widget_text","theme_mods_".get_stylesheet()] as $k){$v=get_option($k);$o[$k]=$v===false?"false (option unreadable)":"readable";}echo wp_json_encode($o,JSON_PRETTY_PRINT);' \
  | tee "$OUT/naive-wordpress-view.json"
new wp eval-file /exporter/export-manifest.php "old-host=$OLD_HOST" > "$OUT/target-naive.json"
expect 1 compare-naive compare "$OUT/source.json" "$OUT/target-naive.json"
code=0; wp-migration-verify crawl "$OLD" "$NEW" "${ROUTES[@]}" --paths "$LAB/paths.txt" --sample 40 --format json \
  > "$OUT/crawl-naive.json" || code=$?
wp-migration-verify crawl "$OLD" "$NEW" "${ROUTES[@]}" --paths "$LAB/paths.txt" --sample 40 > "$OUT/crawl-naive.txt" || true
echo "crawl after naive migration: exit $code (recorded, not asserted: page-level checks do not see serialized damage)"

step "migration 3: clean, then the usual omissions"
import_new source.sql
new wp search-replace "$OLD_HOST" "$NEW_HOST" --all-tables-with-prefix --skip-columns=guid --quiet
copy_files
new wp eval-file /lab/drift.php
new wp eval-file /exporter/export-manifest.php "old-host=$OLD_HOST" > "$OUT/target-drift.json"
expect 1 compare-drift compare "$OUT/source.json" "$OUT/target-drift.json"
expect 1 crawl-drift crawl "$OLD" "$NEW" "${ROUTES[@]}" --paths "$LAB/paths.txt" --sample 40

step "assert the specific findings"
python3 "$LAB/assert_reports.py" "$OUT"
rm -f "$OUT"/*.sql  # dumps are large and fully reproducible; manifests and reports are the evidence
