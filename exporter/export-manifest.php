<?php
/**
 * Export a wp-migration-verify manifest (schema version 1) for the current site.
 *
 * Usage, on the server that hosts the site:
 *   wp eval-file export-manifest.php > manifest.json
 *
 * Read-only: runs SELECT queries and reads files under the uploads directory.
 * It never writes to the database or to wp-content.
 */

if ( ! defined( 'ABSPATH' ) ) {
	fwrite( STDERR, "Run this through WP-CLI: wp eval-file export-manifest.php\n" );
	exit( 2 );
}

global $wpdb;

// Content counts. Revisions and auto-drafts are left out: migrations often prune them on purpose.
$content_counts = array();
foreach ( $wpdb->get_results(
	"SELECT post_type, COUNT(*) AS n FROM {$wpdb->posts}
	 WHERE post_status <> 'auto-draft' AND post_type <> 'revision'
	 GROUP BY post_type ORDER BY post_type"
) as $row ) {
	$content_counts[ $row->post_type ] = (int) $row->n;
}

// Media: every file under the uploads directory, path relative to it.
$media   = array();
$basedir = wp_upload_dir( null, false )['basedir'];
if ( is_dir( $basedir ) ) {
	$it = new RecursiveIteratorIterator(
		new RecursiveDirectoryIterator( $basedir, FilesystemIterator::SKIP_DOTS )
	);
	foreach ( $it as $file ) {
		if ( ! $file->isFile() || 0 === strpos( $file->getFilename(), '.' ) ) {
			continue;
		}
		$media[] = array(
			'path'   => ltrim( str_replace( '\\', '/', substr( $file->getPathname(), strlen( $basedir ) ) ), '/' ),
			'sha256' => hash_file( 'sha256', $file->getPathname() ),
			'size'   => $file->getSize(),
		);
	}
	usort( $media, function ( $a, $b ) { return strcmp( $a['path'], $b['path'] ); } );
}

// URL hosts: absolute URLs in posts, postmeta and options, including JSON-escaped ones (https:\/\/).
// guid is skipped on purpose: GUIDs are identifiers that should keep the old domain.
$url_hosts = array();
$sources   = array(
	array( $wpdb->posts, 'ID', "CONCAT_WS(' ', post_content, post_excerpt)" ),
	array( $wpdb->postmeta, 'meta_id', 'meta_value' ),
	array( $wpdb->options, 'option_id', 'option_value' ),
);
foreach ( $sources as list( $table, $id, $expr ) ) {
	$last = 0;
	do {
		// Keyset pagination keeps memory flat on large tables.
		$rows = $wpdb->get_results( $wpdb->prepare(
			"SELECT {$id} AS id, {$expr} AS v FROM {$table} WHERE {$id} > %d ORDER BY {$id} LIMIT 500",
			$last
		) );
		foreach ( $rows as $row ) {
			$last = (int) $row->id;
			if ( preg_match_all( '#https?:(?:\\\\?/){2}([a-z0-9.-]+)#i', (string) $row->v, $m ) ) {
				foreach ( $m[1] as $host ) {
					$host               = strtolower( rtrim( $host, '.' ) );
					$url_hosts[ $host ] = ( isset( $url_hosts[ $host ] ) ? $url_hosts[ $host ] : 0 ) + 1;
				}
			}
		}
	} while ( count( $rows ) === 500 );
}
ksort( $url_hosts );

// WooCommerce order counts by status: HPOS table when present, else legacy posts.
$woocommerce = null;
if ( class_exists( 'WooCommerce' ) ) {
	$hpos  = $wpdb->prefix . 'wc_orders';
	$query = $wpdb->get_var( $wpdb->prepare( 'SHOW TABLES LIKE %s', $hpos ) ) === $hpos
		? "SELECT status AS s, COUNT(*) AS n FROM {$hpos} WHERE type = 'shop_order' GROUP BY status"
		: "SELECT post_status AS s, COUNT(*) AS n FROM {$wpdb->posts} WHERE post_type = 'shop_order' GROUP BY post_status";
	$order_counts = array();
	foreach ( $wpdb->get_results( $query ) as $row ) {
		$order_counts[ $row->s ] = (int) $row->n;
	}
	ksort( $order_counts );
	$woocommerce = array( 'order_counts' => (object) $order_counts );
}

echo wp_json_encode(
	array(
		'schema'         => 'wp-migration-verify/manifest',
		'schema_version' => 1,
		'generated_at'   => gmdate( 'Y-m-d\TH:i:s\Z' ),
		'generator'      => 'exporter/export-manifest.php',
		'site'           => array( 'name' => get_bloginfo( 'name' ), 'home_url' => home_url() ),
		'content_counts' => (object) $content_counts,
		'media'          => $media,
		'url_hosts'      => (object) $url_hosts,
		'woocommerce'    => $woocommerce,
	),
	JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES
) . "\n";
