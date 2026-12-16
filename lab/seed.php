<?php
/**
 * Seed the OLD lab site with data that real migrations break. Run with:
 *   wp eval-file /lab/seed.php
 * Fictional data only ("Juniper Lane Bakery"). Never run against a real site.
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit( 2 );
}
ini_set( 'memory_limit', '1024M' ); // GD image work in a CLI process; the lab container only
require_once ABSPATH . 'wp-admin/includes/image.php';
require_once ABSPATH . 'wp-admin/includes/file.php';
require_once ABSPATH . 'wp-admin/includes/media.php';

global $wpdb;
$home = untrailingslashit( home_url() );          // http://old-shop.example.test
$host = wp_parse_url( $home, PHP_URL_HOST );

// .htaccess so pretty permalinks and wp-sitemap.xml work under Apache.
file_put_contents( ABSPATH . '.htaccess', "# BEGIN WordPress\n<IfModule mod_rewrite.c>\nRewriteEngine On\nRewriteBase /\n"
	. "RewriteRule ^index\\.php$ - [L]\nRewriteCond %{REQUEST_FILENAME} !-f\nRewriteCond %{REQUEST_FILENAME} !-d\n"
	. "RewriteRule . /index.php [L]\n</IfModule>\n# END WordPress\n" );

// ---- Uploads: six generated JPEGs, imported as attachments so WordPress makes its sizes.
$attachments = array();
foreach ( array( 'sourdough-loaf', 'rye-loaf', 'croissant-tray', 'wedding-cake', 'flour-sacks', 'shop-front' ) as $i => $slug ) {
	$img = imagecreatetruecolor( 1200, 800 );
	imagefill( $img, 0, 0, imagecolorallocate( $img, 40 + 30 * $i, 90, 140 - 15 * $i ) );
	imagestring( $img, 5, 40, 40, "Juniper Lane Bakery (fictional) - {$slug}", imagecolorallocate( $img, 255, 255, 255 ) );
	$tmp = wp_tempnam( $slug . '.jpg' );
	imagejpeg( $img, $tmp, 85 );
	$up  = wp_upload_bits( $slug . '.jpg', null, file_get_contents( $tmp ), '2026/11' );
	$id  = wp_insert_attachment( array( 'post_mime_type' => 'image/jpeg', 'post_title' => $slug, 'post_status' => 'inherit' ), $up['file'] );
	wp_update_attachment_metadata( $id, wp_generate_attachment_metadata( $id, $up['file'] ) );
	$attachments[ $slug ] = $id;
	@unlink( $tmp );
}
// A file that only lives on disk (theme assets, plugin exports, manual uploads).
wp_upload_bits( 'price-list.pdf', null, "%PDF-1.4\n% fictional price list\n", '2026/10' );

// ---- Content with references to the old host in every encoding WordPress data uses.
$hero = wp_get_attachment_url( $attachments['shop-front'] );
$pages = array();
foreach ( array( 'Menu', 'Wholesale', 'Contact', 'About us' ) as $title ) {
	$pages[ $title ] = wp_insert_post( array(
		'post_type'    => 'page',
		'post_status'  => 'publish',
		'post_title'   => $title,
		'post_content' => "<!-- wp:paragraph --><p>{$title} page. Café crème, pâtisserie, 🥐 croissants.</p><!-- /wp:paragraph -->"
			. "<!-- wp:image --><figure><img src=\"{$hero}\" alt=\"\"/></figure><!-- /wp:image -->",
	) );
}
for ( $n = 1; $n <= 12; $n++ ) {
	wp_insert_post( array(
		'post_type'    => 'post',
		'post_status'  => 'publish',
		'post_title'   => "Bake day {$n}",
		'post_date'    => sprintf( '2026-%02d-%02d 09:00:00', 1 + $n % 11, 1 + $n ),
		'post_content' => "<p>Fresh batch {$n}. See the <a href=\"{$home}/menu/\">menu</a>"
			. ' and <a href="//' . $host . '/wholesale/">wholesale</a> pages.</p>'
			. '<p><a href="https://social.example.net/share?u=' . rawurlencode( "{$home}/bake-day-{$n}/" ) . '">Share</a></p>',
	) );
}

// Page-builder style layout: JSON with escaped slashes in postmeta.
update_post_meta( $pages['Menu'], '_wpmv_builder_data', wp_slash( wp_json_encode( array(
	array( 'id' => 'a1', 'widget' => 'image', 'settings' => array( 'image' => array( 'url' => $hero, 'id' => $attachments['shop-front'] ) ) ),
	array( 'id' => 'a2', 'widget' => 'button', 'settings' => array( 'link' => array( 'url' => "{$home}/wholesale/" ) ) ),
) ) ) );
// Serialized arrays holding URLs: the values a naive text replace corrupts.
update_post_meta( $pages['Contact'], '_wpmv_map_settings', array( 'embed' => "{$home}/map/", 'zoom' => 14, 'pin' => $hero ) );
update_option( 'wpmv_demo_settings', array(
	'logo'          => wp_get_attachment_url( $attachments['sourdough-loaf'] ),
	'support_url'   => "{$home}/contact/",
	'cookie_domain' => $host,                     // bare host, no scheme
	'social'        => array( 'share_base' => "{$home}/?share=1" ),
) );
set_theme_mod( 'header_image', wp_get_attachment_url( $attachments['croissant-tray'] ) );
set_theme_mod( 'wpmv_footer_link', "{$home}/about-us/" );
update_option( 'widget_text', array(
	2              => array( 'title' => 'Visit us', 'text' => "<a href=\"{$home}/contact/\">Opening hours</a>", 'filter' => true ),
	'_multiwidget' => 1,
) );
update_option( 'wpmv_plain_note', 'Orders: orders@' . $host );  // bare host in an email address

// Front page and sitemap-friendly settings.
update_option( 'show_on_front', 'page' );
update_option( 'page_on_front', $pages['Menu'] );
update_option( 'blog_public', '1' );
update_option( 'timezone_string', 'Europe/London' );

// ---- Users and roles.
foreach ( array( 'editor' => 2, 'shop_manager' => 1, 'customer' => 8 ) as $role => $count ) {
	for ( $i = 1; $i <= $count; $i++ ) {
		wp_insert_user( array( 'user_login' => "{$role}{$i}", 'user_pass' => wp_generate_password( 24 ),
			'user_email' => "{$role}{$i}@example.test", 'role' => $role ) );
	}
}

// ---- WooCommerce: HPOS authoritative with compatibility sync on, products, orders, subscriptions.
update_option( 'woocommerce_custom_orders_table_data_sync_enabled', 'yes' );
update_option( 'woocommerce_custom_orders_table_enabled', 'yes' );
$products = array();
foreach ( array( 'Sourdough loaf' => '6.50', 'Rye loaf' => '5.80', 'Croissant box' => '12.00', 'Wedding cake deposit' => '150.00' ) as $name => $price ) {
	$p = new WC_Product_Simple();
	$p->set_name( $name );
	$p->set_regular_price( $price );
	$p->set_status( 'publish' );
	$products[] = $p->save();
}
$customers = get_users( array( 'role' => 'customer', 'fields' => 'ID' ) );
$statuses  = array_merge( array_fill( 0, 14, 'completed' ), array_fill( 0, 4, 'processing' ),
	array( 'on-hold', 'on-hold', 'refunded', 'cancelled', 'pending' ) );
foreach ( $statuses as $i => $status ) {
	$order = wc_create_order( array( 'customer_id' => (int) $customers[ $i % count( $customers ) ] ) );
	$order->add_product( wc_get_product( $products[ $i % count( $products ) ] ), 1 + $i % 3 );
	$order->set_billing_email( "customer{$i}@example.test" );
	$order->calculate_totals();
	$order->set_status( $status );
	$order->save();
}
// WooCommerce Subscriptions is a paid plugin and is not installed in the lab. Its storage is
// simulated with rows of type shop_subscription in the HPOS table, which is what the exporter counts.
$orders_table = $wpdb->prefix . 'wc_orders';
foreach ( array( 'wc-active', 'wc-active', 'wc-active', 'wc-on-hold', 'wc-cancelled' ) as $i => $status ) {
	$wpdb->insert( $orders_table, array( 'id' => 900001 + $i, 'status' => $status, 'type' => 'shop_subscription',
		'currency' => 'GBP', 'total_amount' => '20.00', 'customer_id' => (int) $customers[ $i ],
		'date_created_gmt' => '2026-11-01 10:00:00', 'date_updated_gmt' => '2026-11-01 10:00:00' ) );
}

// ---- A plugin's own table and the mu-plugin that reads it (both are easy to leave behind).
$charset = $wpdb->get_charset_collate();
$wpdb->query( "CREATE TABLE {$wpdb->prefix}wpmv_redirects (id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
	source VARCHAR(191) NOT NULL, target VARCHAR(255) NOT NULL, code SMALLINT NOT NULL DEFAULT 301) {$charset}" );
foreach ( array( '/old-menu/' => '/menu/', '/trade/' => '/wholesale/', '/find-us/' => '/contact/' ) as $from => $to ) {
	$wpdb->insert( "{$wpdb->prefix}wpmv_redirects", array( 'source' => $from, 'target' => $to ) );
}
wp_mkdir_p( WPMU_PLUGIN_DIR );
copy( '/lab/wpmv-redirects.php', WPMU_PLUGIN_DIR . '/wpmv-redirects.php' );

// ---- Cron: a recurring site job next to WooCommerce's own.
if ( ! wp_next_scheduled( 'wpmv_nightly_report' ) ) {
	wp_schedule_event( time() + 3600, 'daily', 'wpmv_nightly_report' );
}

echo "seeded {$host}: " . count( $attachments ) . ' images, ' . count( $statuses ) . " orders, 5 subscriptions\n";
