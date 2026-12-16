<?php
/**
 * Export a wp-migration-verify manifest (schema version 2) for the current site.
 *
 * Usage, on the server that hosts the site:
 *   wp eval-file export-manifest.php > manifest.json
 *   wp eval-file export-manifest.php old-host=old.example.com hash-sample=16 > manifest.json
 *
 * Arguments (all optional, key=value):
 *   old-host=HOST     also count bare and protocol-relative references to HOST, per table,
 *                     column and key (repeatable). Absolute URLs are always inventoried.
 *   hash-sample=N     sha256 one upload in N (chosen by a hash of the path, so the source
 *                     and the target sample the same files). Sizes are always recorded.
 *                     Default 1 (hash every file).
 *
 * Read-only: SELECT / SHOW queries, unserialize() with allowed_classes=false, and file
 * reads under the uploads directory. It never writes to the database or to wp-content.
 * The manifest contains table names, option names, meta keys, hosts, file paths, counts,
 * plugin versions and setting values listed below. It does not contain post content,
 * option values (except the listed settings), user names or emails.
 */

if ( ! defined( 'ABSPATH' ) ) {
	fwrite( STDERR, "Run this through WP-CLI: wp eval-file export-manifest.php\n" );
	exit( 2 );
}

const WPMV_EXPORTER_VERSION = '0.2.0';
const WPMV_BATCH            = 100;
const WPMV_MAX_LISTED       = 500;

/**
 * @param array<int, string>|null $args
 * @return array{'old-host': array<int, string>, 'hash-sample': int}
 */
function wpmv_options( ?array $args ): array {
	$opts = array(
		'old-host'    => array(),
		'hash-sample' => 1,
	);
	foreach ( $args ?? array() as $wpmv_arg ) {
		$wpmv_kv = explode( '=', (string) $wpmv_arg, 2 );
		if ( 2 !== count( $wpmv_kv ) || ! array_key_exists( $wpmv_kv[0], $opts ) ) {
			fwrite( STDERR, "Unknown argument '{$wpmv_arg}'. Use old-host=HOST or hash-sample=N.\n" );
			exit( 2 );
		}
		if ( 'old-host' === $wpmv_kv[0] ) {
			$host = strtolower( trim( $wpmv_kv[1] ) );
			if ( '' !== $host ) {
				$opts['old-host'][] = $host;
			}
		} elseif ( ! ctype_digit( $wpmv_kv[1] ) || (int) $wpmv_kv[1] < 1 ) {
			fwrite( STDERR, "hash-sample must be a positive integer.\n" );
			exit( 2 );
		} else {
			$opts['hash-sample'] = (int) $wpmv_kv[1];
		}
	}
	return $opts;
}

/** @var array<int, string>|null $args WP-CLI passes positional arguments to eval-file in $args. */
$wpmv_opts = wpmv_options( $args ?? null );

/**
 * Same patterns as src/wp_migration_verify/urls.py (a differential test runs both).
 *
 * @return array<string, int> host => count
 */
function wpmv_scheme_hosts( string $value ): array {
	$out = array();
	if ( preg_match_all( '~https?(?::/{2}|:(?:\\\\+/){2}|%3a%2f%2f)([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)~i', $value, $m ) ) {
		foreach ( $m[1] as $host ) {
			$host         = strtolower( $host );
			$out[ $host ] = ( $out[ $host ] ?? 0 ) + 1;
		}
	}
	return $out;
}

/** @param array<int, string> $hosts */
function wpmv_host_pattern( array $hosts ): ?string {
	$hosts = array_values( array_filter( $hosts, function ( $h ) { return '' !== trim( $h ); } ) );
	if ( ! $hosts ) {
		return null;
	}
	usort( $hosts, function ( $a, $b ) { return strlen( $b ) - strlen( $a ); } );
	$alts = implode( '|', array_map( function ( $h ) { return preg_quote( $h, '~' ); }, array_unique( $hosts ) ) );
	return '~(?:(?<=%2f|%40)|(?<![a-z0-9.-]))((?:[a-z0-9-]+\.)*(?:' . $alts . '))(?![a-z0-9-]|\.[a-z0-9])~i';
}

function wpmv_classify( string $prefix ): string {
	$p = strtolower( $prefix );
	if ( preg_match( '~https?%3a%2f%2f\z~', $p ) ) {
		return 'url_encoded';
	}
	if ( preg_match( '~https?:(?:\\\\+/){2}\z~', $p ) ) {
		return 'json_escaped';
	}
	if ( preg_match( '~https?://\z~', $p ) ) {
		return 'plain';
	}
	if ( '//' === substr( $p, -2 ) || preg_match( '~(?:\\\\+/){2}\z~', $p ) ) {
		return 'protocol_relative';
	}
	return 'bare';
}

/** @return array<string, int> "host\tencoding" => count */
function wpmv_host_refs( string $value, string $pattern ): array {
	$out = array();
	if ( preg_match_all( $pattern, $value, $m, PREG_OFFSET_CAPTURE ) ) {
		foreach ( $m[1] as $hit ) {
			$start = $hit[1];
			$from  = max( 0, $start - 32 );
			$k     = strtolower( $hit[0] ) . "\t" . wpmv_classify( substr( $value, $from, $start - $from ) );
			$out[ $k ] = ( $out[ $k ] ?? 0 ) + 1;
		}
	}
	return $out;
}

/**
 * WordPress's own is_serialized(): the exact test maybe_unserialize() applies on read.
 */
function wpmv_is_serialized( string $data ): bool {
	return function_exists( 'is_serialized' ) ? is_serialized( $data ) : false;
}

/**
 * Where a serialized value breaks: the first s:N:"..." whose declared length is wrong.
 * PHP's own unserialize() decides valid/broken; this only adds a location for the report.
 *
 * @return array<string, int|string>
 */
function wpmv_serial_error( string $data ): array {
	$pos = 0;
	$len = strlen( $data );
	while ( preg_match( '~s:(\d+):"~', $data, $m, PREG_OFFSET_CAPTURE, $pos ) ) {
		$at    = $m[0][1];
		$n     = (int) $m[1][0];
		$start = $at + strlen( $m[0][0] );
		if ( $start + $n + 2 <= $len && '";' === substr( $data, $start + $n, 2 ) ) {
			$pos = $start + $n + 2;
			continue;
		}
		$actual = null;
		$search = $start;
		while ( false !== ( $end = strpos( $data, '";', $search ) ) ) {
			$after = $end + 2;
			if ( $after === $len || preg_match( '~\G(?:[Nbidsa]:|[OCSrRE]:|N;|\})~', $data, $mm, 0, $after ) ) {
				$actual = $end - $start;
				break;
			}
			$search = $end + 1;
		}
		$err = array(
			'offset'   => $at,
			'declared' => $n,
			'message'  => "string declares {$n} bytes but the closing quote is not there"
				. ( null !== $actual ? sprintf( '; the text runs %d bytes (%+d)', $actual, $actual - $n ) : '' ),
		);
		if ( null !== $actual ) {
			$err['actual'] = $actual;
			$err['delta']  = $actual - $n;
		}
		return $err;
	}
	return array( 'offset' => 0, 'message' => 'PHP unserialize() rejects this value' );
}

/**
 * @param array{old-host: array<int, string>, hash-sample: int} $opts
 * @return array<string, mixed>
 */
function wpmv_export( array $opts ): array {
	global $wpdb;
	$prefix = $wpdb->base_prefix;
	$strip  = function ( string $table ) use ( $prefix ): string {
		return 0 === strpos( $table, $prefix ) ? substr( $table, strlen( $prefix ) ) : $table;
	};

	// ---- Tables: engine, collation, exact row counts.
	$tables = array();
	$like   = $wpdb->esc_like( $prefix ) . '%';
	$rows   = $wpdb->get_results( $wpdb->prepare(
		'SELECT TABLE_NAME AS n, ENGINE AS e, TABLE_COLLATION AS c FROM information_schema.TABLES
		 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = %s AND TABLE_NAME LIKE %s ORDER BY TABLE_NAME',
		'BASE TABLE',
		$like
	) );
	foreach ( $rows as $t ) {
		$tables[ $strip( $t->n ) ] = array(
			'engine'    => $t->e,
			'collation' => $t->c,
			'rows'      => (int) $wpdb->get_var( "SELECT COUNT(*) FROM `{$t->n}`" ),
			'_name'     => $t->n,
		);
	}

	// ---- One pass over every text column of every table: URL hosts, old-host refs,
	// serialized integrity, double-encoded UTF-8.
	$key_columns = array(
		'options' => 'option_name', 'sitemeta' => 'meta_key', 'postmeta' => 'meta_key', 'usermeta' => 'meta_key',
		'termmeta' => 'meta_key', 'commentmeta' => 'meta_key', 'posts' => 'post_type',
		'wc_orders_meta' => 'meta_key', 'woocommerce_order_itemmeta' => 'meta_key',
	);
	$pattern       = wpmv_host_pattern( $opts['old-host'] );
	$url_hosts     = array();
	$url_refs      = array();
	$ser_checked   = 0;
	$broken        = array();
	$broken_total  = 0;
	$mojibake      = array();
	$values        = 0;
	foreach ( $tables as $short => $info ) {
		$table = $info['_name'];
		$cols  = $wpdb->get_col( $wpdb->prepare(
			"SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
			 AND DATA_TYPE IN ('char','varchar','tinytext','text','mediumtext','longtext','blob','mediumblob','longblob')
			 ORDER BY ORDINAL_POSITION",
			$table
		) );
		if ( ! $cols ) {
			continue;
		}
		$pk      = $wpdb->get_col( "SHOW KEYS FROM `{$table}` WHERE Key_name = 'PRIMARY'", 4 );
		$pk      = 1 === count( $pk ) ? $pk[0] : null;
		$key_col = null;
		foreach ( $key_columns as $suffix => $kc ) {
			if ( substr( $short, -strlen( $suffix ) ) === $suffix ) {
				$key_col = $kc;
				break;
			}
		}
		$select = array_unique( array_merge( $pk ? array( $pk ) : array(), $key_col ? array( $key_col ) : array(), $cols ) );
		$list   = implode( ', ', array_map( function ( $c ) { return "`{$c}`"; }, $select ) );
		$last   = null;
		$offset = 0;
		do {
			if ( $pk ) {
				// Keyset pagination keeps memory flat and stays fast on large tables.
				$sql = null === $last
					? "SELECT {$list} FROM `{$table}` ORDER BY `{$pk}` LIMIT " . WPMV_BATCH
					: $wpdb->prepare( "SELECT {$list} FROM `{$table}` WHERE `{$pk}` > %s ORDER BY `{$pk}` LIMIT " . WPMV_BATCH, $last );
			} else {
				$sql     = "SELECT {$list} FROM `{$table}` LIMIT {$offset}, " . WPMV_BATCH;
				$offset += WPMV_BATCH;
			}
			$batch = $wpdb->get_results( $sql, ARRAY_A );
			foreach ( $batch as $row ) {
				if ( $pk ) {
					$last = $row[ $pk ];
				}
				$key = $key_col && isset( $row[ $key_col ] ) ? (string) $row[ $key_col ] : '';
				foreach ( $cols as $col ) {
					$v = $row[ $col ];
					if ( null === $v || strlen( $v ) < 4 || ( 'posts' === $short && 'guid' === $col ) ) {
						continue; // GUIDs are identifiers and keep the old host on purpose.
					}
					++$values;
					$loc = "{$short}.{$col}";
					foreach ( wpmv_scheme_hosts( $v ) as $h => $n ) {
						$url_hosts[ $h ] = ( $url_hosts[ $h ] ?? 0 ) + $n;
					}
					if ( $pattern ) {
						foreach ( wpmv_host_refs( $v, $pattern ) as $he => $n ) {
							$rk              = "{$loc}\t{$key}\t{$he}";
							$url_refs[ $rk ] = ( $url_refs[ $rk ] ?? 0 ) + $n;
						}
					}
					if ( wpmv_is_serialized( $v ) ) {
						++$ser_checked;
						$t = trim( $v );
						// allowed_classes=false: never instantiate objects from the database.
						if ( false === @unserialize( $t, array( 'allowed_classes' => false ) ) && 'b:0;' !== $t ) {
							++$broken_total;
							if ( count( $broken ) < WPMV_MAX_LISTED ) {
								$broken[] = array(
									'location' => $loc,
									'key'      => $key,
									'id'       => $pk ? (string) $row[ $pk ] : '',
									'bytes'    => strlen( $v ),
									'hosts'    => array_keys( wpmv_scheme_hosts( $v ) ),
									'error'    => wpmv_serial_error( $t ),
								);
							}
						}
					}
					if ( preg_match( '/\xC3[\x82\x83]\xC2[\x80-\xBF]|\xC3\xA2\xE2\x82\xAC/', $v ) ) {
						$mojibake[ $loc ] = ( $mojibake[ $loc ] ?? 0 ) + 1;
					}
				}
			}
		} while ( count( $batch ) === WPMV_BATCH );
	}
	ksort( $url_hosts );
	ksort( $mojibake );
	$refs = array();
	foreach ( $url_refs as $rk => $n ) {
		list( $loc, $key, $host, $enc ) = explode( "\t", $rk );
		$refs[] = array( 'location' => $loc, 'key' => $key, 'host' => $host, 'encoding' => $enc, 'count' => $n );
	}
	usort( $refs, function ( $a, $b ) {
		return strcmp( implode( "\t", $a ), implode( "\t", $b ) );
	} );

	// ---- Content counts. Revisions and auto-drafts are left out: migrations often prune them.
	$content_counts = array();
	foreach ( $wpdb->get_results(
		"SELECT post_type, COUNT(*) AS n FROM {$wpdb->posts}
		 WHERE post_status <> 'auto-draft' AND post_type <> 'revision'
		 GROUP BY post_type ORDER BY post_type"
	) as $row ) {
		$content_counts[ $row->post_type ] = (int) $row->n;
	}

	// ---- Uploads: every file with size; sha256 for every file or a deterministic sample.
	$files   = array();
	$basedir = wp_upload_dir( null, false )['basedir'];
	$sample  = $opts['hash-sample'];
	if ( is_dir( $basedir ) ) {
		$it = new RecursiveIteratorIterator(
			new RecursiveDirectoryIterator( $basedir, FilesystemIterator::SKIP_DOTS )
		);
		foreach ( $it as $file ) {
			if ( ! $file->isFile() || 0 === strpos( $file->getFilename(), '.' ) ) {
				continue;
			}
			$path    = ltrim( str_replace( '\\', '/', substr( $file->getPathname(), strlen( $basedir ) ) ), '/' );
			$hashed  = 1 === $sample || 0 === hexdec( substr( hash( 'sha256', $path ), 0, 8 ) ) % $sample;
			$files[] = array(
				'path'   => $path,
				'sha256' => $hashed ? hash_file( 'sha256', $file->getPathname() ) : null,
				'size'   => $file->getSize(),
			);
		}
		usort( $files, function ( $a, $b ) { return strcmp( $a['path'], $b['path'] ); } );
	}
	// Attachments whose file (or generated size) is not on disk.
	$att_missing = array();
	foreach ( $wpdb->get_results(
		"SELECT p.ID AS id, f.meta_value AS file, m.meta_value AS meta FROM {$wpdb->posts} p
		 JOIN {$wpdb->postmeta} f ON f.post_id = p.ID AND f.meta_key = '_wp_attached_file'
		 LEFT JOIN {$wpdb->postmeta} m ON m.post_id = p.ID AND m.meta_key = '_wp_attachment_metadata'
		 WHERE p.post_type = 'attachment' ORDER BY p.ID"
	) as $att ) {
		if ( preg_match( '~^https?://~i', $att->file ) ) {
			continue; // offloaded media (object storage plugins); not on this disk by design
		}
		$wanted = array( $att->file );
		$meta   = $att->meta ? @unserialize( $att->meta, array( 'allowed_classes' => false ) ) : false;
		if ( is_array( $meta ) && ! empty( $meta['sizes'] ) && is_array( $meta['sizes'] ) ) {
			$dir = dirname( $att->file );
			foreach ( $meta['sizes'] as $size ) {
				if ( is_array( $size ) && ! empty( $size['file'] ) ) {
					$wanted[] = ( '.' === $dir ? '' : $dir . '/' ) . $size['file'];
				}
			}
		}
		foreach ( array_unique( $wanted ) as $rel ) {
			if ( ! file_exists( $basedir . '/' . $rel ) ) {
				$att_missing[] = $rel;
			}
		}
	}
	sort( $att_missing );

	// ---- Settings that break a site when they change. Values only for these keys.
	$settings = array();
	foreach ( array( 'blog_public', 'permalink_structure', 'users_can_register', 'default_role', 'timezone_string',
		'gmt_offset', 'WPLANG', 'show_on_front', 'page_on_front', 'page_for_posts', 'blog_charset' ) as $opt ) {
		$val              = get_option( $opt, null );
		$settings[ $opt ] = null === $val ? null : ( is_scalar( $val ) ? (string) $val : wp_json_encode( $val ) );
	}

	// ---- Users and roles, cron, plugins, theme.
	$counted = count_users( 'memory' );
	$roles   = array();
	foreach ( $counted['avail_roles'] as $role => $n ) {
		if ( 'none' !== $role && $n > 0 ) {
			$roles[ $role ] = (int) $n;
		}
	}
	ksort( $roles );

	$recurring = array();
	$single    = 0;
	foreach ( (array) _get_cron_array() as $hooks ) {
		foreach ( (array) $hooks as $hook => $events ) {
			foreach ( (array) $events as $event ) {
				if ( ! empty( $event['schedule'] ) ) {
					$recurring[ $hook ] = ( $recurring[ $hook ] ?? 0 ) + 1;
				} else {
					++$single;
				}
			}
		}
	}
	ksort( $recurring );

	require_once ABSPATH . 'wp-admin/includes/plugin.php';
	$all    = get_plugins();
	$active = array();
	$names  = (array) get_option( 'active_plugins', array() );
	if ( is_multisite() ) {
		$names = array_merge( $names, array_keys( (array) get_site_option( 'active_sitewide_plugins', array() ) ) );
	}
	foreach ( array_unique( $names ) as $p ) {
		$active[ $p ] = isset( $all[ $p ] ) ? (string) $all[ $p ]['Version'] : null;
	}
	ksort( $active );
	$mu = array();
	foreach ( get_mu_plugins() as $file => $data ) {
		$mu[ $file ] = (string) $data['Version'];
	}
	ksort( $mu );
	$dropins = array_keys( get_dropins() );
	sort( $dropins );
	$theme = wp_get_theme();

	// ---- WooCommerce: order counts from the authoritative store, HPOS sync state, subscriptions.
	$woo = null;
	if ( class_exists( 'WooCommerce' ) ) {
		$orders_table = $wpdb->prefix . 'wc_orders';
		$has_table    = $wpdb->get_var( $wpdb->prepare( 'SHOW TABLES LIKE %s', $orders_table ) ) === $orders_table;
		$enabled      = 'yes' === get_option( 'woocommerce_custom_orders_table_enabled' );
		$sync         = 'yes' === get_option( 'woocommerce_custom_orders_table_data_sync_enabled' );
		$count_by     = function ( string $sql ) use ( $wpdb ): array {
			$out = array();
			foreach ( $wpdb->get_results( $sql ) as $r ) {
				$out[ $r->s ] = (int) $r->n;
			}
			ksort( $out );
			return $out;
		};
		$order_counts = $enabled && $has_table
			? $count_by( "SELECT status AS s, COUNT(*) AS n FROM {$orders_table} WHERE type = 'shop_order' GROUP BY status" )
			: $count_by( "SELECT post_status AS s, COUNT(*) AS n FROM {$wpdb->posts} WHERE post_type = 'shop_order' GROUP BY post_status" );
		$subs         = $enabled && $has_table
			? $count_by( "SELECT status AS s, COUNT(*) AS n FROM {$orders_table} WHERE type = 'shop_subscription' GROUP BY status" )
			: $count_by( "SELECT post_status AS s, COUNT(*) AS n FROM {$wpdb->posts} WHERE post_type = 'shop_subscription' GROUP BY post_status" );
		$legacy       = (int) $wpdb->get_var( "SELECT COUNT(*) FROM {$wpdb->posts} WHERE post_type = 'shop_order'" );
		$placeholders = (int) $wpdb->get_var( "SELECT COUNT(*) FROM {$wpdb->posts} WHERE post_type = 'shop_order_placehold'" );
		$hpos         = array(
			'enabled'                 => $enabled,
			'sync'                    => $sync,
			'orders_table'            => $has_table ? (int) $wpdb->get_var( "SELECT COUNT(*) FROM {$orders_table} WHERE type = 'shop_order'" ) : null,
			'legacy_posts'            => $legacy,
			'placeholders'            => $placeholders,
			'missing_in_posts'        => $has_table ? (int) $wpdb->get_var(
				"SELECT COUNT(*) FROM {$orders_table} o LEFT JOIN {$wpdb->posts} p ON p.ID = o.id AND p.post_type = 'shop_order'
				 WHERE o.type = 'shop_order' AND p.ID IS NULL"
			) : null,
			'missing_in_orders_table' => $has_table ? (int) $wpdb->get_var(
				"SELECT COUNT(*) FROM {$wpdb->posts} p LEFT JOIN {$orders_table} o ON o.id = p.ID
				 WHERE p.post_type = 'shop_order' AND o.id IS NULL"
			) : null,
		);
		$woo = array(
			'version'       => defined( 'WC_VERSION' ) ? WC_VERSION : null,
			'order_counts'  => (object) $order_counts,
			'hpos'          => $hpos,
			'subscriptions' => $subs ? (object) $subs : null,
		);
	}

	foreach ( $tables as &$t ) {
		unset( $t['_name'] );
	}
	unset( $t );

	return array(
		'schema'         => 'wp-migration-verify/manifest',
		'schema_version' => 2,
		'generated_at'   => gmdate( 'Y-m-d\TH:i:s\Z' ),
		'generator'      => 'exporter/export-manifest.php ' . WPMV_EXPORTER_VERSION,
		'site'           => array(
			'name'         => get_bloginfo( 'name' ),
			'home_url'     => home_url(),
			'siteurl'      => site_url(),
			'wp_version'   => get_bloginfo( 'version' ),
			'php_version'  => PHP_VERSION,
			'db_server'    => $wpdb->db_server_info(),
			'multisite'    => is_multisite(),
			'table_prefix' => $prefix,
		),
		'settings'       => $settings,
		'database'       => array(
			'charset' => defined( 'DB_CHARSET' ) ? DB_CHARSET : null,
			'collate' => defined( 'DB_COLLATE' ) ? DB_COLLATE : null,
			'tables'  => (object) $tables,
		),
		'content_counts' => (object) $content_counts,
		'media'          => array(
			'hash_sample'         => $sample,
			'files'               => $files,
			'attachments_missing' => array_slice( $att_missing, 0, WPMV_MAX_LISTED ),
		),
		'url_hosts'      => (object) $url_hosts,
		'url_scan'       => array( 'old_hosts' => $opts['old-host'], 'values_scanned' => $values ),
		'url_refs'       => $refs,
		'serialized'     => array( 'checked' => $ser_checked, 'broken_total' => $broken_total, 'broken' => $broken ),
		'mojibake'       => (object) $mojibake,
		'users'          => array( 'total' => (int) $counted['total_users'], 'roles' => (object) $roles ),
		'cron'           => array( 'recurring' => (object) $recurring, 'single' => $single ),
		'plugins'        => array( 'active' => (object) $active, 'mu' => (object) $mu, 'dropins' => $dropins ),
		'theme'          => array(
			'stylesheet' => $theme->get_stylesheet(),
			'template'   => $theme->get_template(),
			'version'    => (string) $theme->get( 'Version' ),
		),
		'woocommerce'    => $woo,
	);
}

echo wp_json_encode( wpmv_export( $wpmv_opts ), JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES ) . "\n";
