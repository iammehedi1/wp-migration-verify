<?php
/**
 * Plugin Name: Lab redirects (fictional)
 * Description: Reads 301s from the {prefix}wpmv_redirects table. Stands in for a redirect plugin whose
 *              table and mu-plugin file are easy to leave behind in a migration.
 * Version: 1.0.0
 */

add_action( 'template_redirect', function () {
	global $wpdb;
	$path  = wp_parse_url( $_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH );
	$table = $wpdb->prefix . 'wpmv_redirects';
	if ( $wpdb->get_var( $wpdb->prepare( 'SHOW TABLES LIKE %s', $table ) ) !== $table ) {
		return;
	}
	$row = $wpdb->get_row( $wpdb->prepare( "SELECT target, code FROM {$table} WHERE source = %s", $path ) );
	if ( $row ) {
		wp_redirect( home_url( $row->target ), (int) $row->code );
		exit;
	}
}, 1 );
