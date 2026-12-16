<?php
/**
 * Damage the NEW lab site the way incomplete migrations do. Run after a clean migration:
 *   wp eval-file /lab/drift.php
 * Every change below must be caught by `compare` or `crawl` (lab/assert_reports.py).
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit( 2 );
}
ini_set( 'memory_limit', '1024M' ); // GD image work in a CLI process; the lab container only
global $wpdb;
$base = wp_upload_dir( null, false )['basedir'];

// Uploads: an original image and one generated size not copied; a non-attachment file lost.
$rye  = get_page_by_path( 'rye-loaf', OBJECT, 'attachment' );
$cake = get_page_by_path( 'wedding-cake', OBJECT, 'attachment' );
unlink( get_attached_file( $rye->ID ) );
$meta = wp_get_attachment_metadata( $cake->ID );
unlink( $base . '/2026/11/' . $meta['sizes']['medium']['file'] );
unlink( $base . '/2026/10/price-list.pdf' );

// The dump skipped a plugin table and the mu-plugins folder was not copied.
$wpdb->query( "DROP TABLE {$wpdb->prefix}wpmv_redirects" );
unlink( WPMU_PLUGIN_DIR . '/wpmv-redirects.php' );

// Staging setting carried over; a recurring job lost; a table converted to 3-byte utf8.
update_option( 'blog_public', '0' );
wp_clear_scheduled_hook( 'wpmv_nightly_report' );
$wpdb->query( "ALTER TABLE {$wpdb->terms} CONVERT TO CHARACTER SET utf8mb3 COLLATE utf8mb3_general_ci" );

// Orders: two completed orders missing; one order's legacy copy gone while sync is on.
$completed = wc_get_orders( array( 'status' => 'completed', 'limit' => 2, 'orderby' => 'id', 'order' => 'ASC', 'return' => 'ids' ) );
foreach ( $completed as $id ) {
	$wpdb->delete( $wpdb->prefix . 'wc_orders', array( 'id' => $id ) );
	$wpdb->delete( $wpdb->posts, array( 'ID' => $id ) );
}
$processing = wc_get_orders( array( 'status' => 'processing', 'limit' => 1, 'return' => 'ids' ) );
$wpdb->delete( $wpdb->posts, array( 'ID' => $processing[0] ) );
$wpdb->delete( $wpdb->prefix . 'wc_orders', array( 'type' => 'shop_subscription', 'status' => 'wc-on-hold' ) );

// An unexpected administrator; text that went through a latin1 round trip.
wp_insert_user( array( 'user_login' => 'temp-admin', 'user_pass' => wp_generate_password( 24 ),
	'user_email' => 'temp-admin@example.test', 'role' => 'administrator' ) );
$about = get_page_by_path( 'about-us' );
$wpdb->update( $wpdb->posts, array( 'post_content' => mb_convert_encoding( $about->post_content, 'UTF-8', 'ISO-8859-1' ) ),
	array( 'ID' => $about->ID ) );

echo "drift applied\n";
