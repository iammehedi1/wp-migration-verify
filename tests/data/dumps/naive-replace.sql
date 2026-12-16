-- MySQL dump 10.13  Distrib 11.4.4-MariaDB, for debian-linux-gnu (x86_64)
--
-- Host: 127.0.0.1    Database: wp
/*!40101 SET NAMES utf8mb4 */;
DROP TABLE IF EXISTS `wp_options`;
CREATE TABLE `wp_options` (
  `option_id` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `option_name` varchar(191) NOT NULL DEFAULT '',
  `option_value` longtext NOT NULL,
  `autoload` varchar(20) NOT NULL DEFAULT 'yes',
  PRIMARY KEY (`option_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_520_ci;
INSERT INTO `wp_options` VALUES (1,'siteurl','https://www.new-shop.example.test','yes'),(2,'home','https://www.new-shop.example.test','yes'),(3,'widget_text','a:2:{i:2;a:2:{s:5:"title";s:8:"Visit us";s:4:"text";s:60:"<a href="https://www.new-shop.example.test/contact/">Contact</a>";}s:12:"_multiwidget";i:1;}','yes'),(4,'theme_mods_twentytwentyfour','a:3:{s:11:"custom_logo";i:12;s:12:"header_image";s:67:"https://www.new-shop.example.test/wp-content/uploads/2026/11/header.jpg";s:18:"nav_menu_locations";a:1:{s:7:"primary";i:3;}}','yes'),(5,'blogdescription','It\'s a café','yes');
CREATE TABLE `wp_posts` (
  `ID` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `post_content` longtext NOT NULL,
  `post_type` varchar(20) NOT NULL DEFAULT 'post',
  `guid` varchar(255) NOT NULL DEFAULT '',
  PRIMARY KEY (`ID`)
) ENGINE=InnoDB;
INSERT INTO `wp_posts` VALUES (10,'<p>Order at <a href="https://www.new-shop.example.test/shop/">our shop</a>. Share: https%3A%2F%2Fwww.new-shop.example.test%2Fshop%2F</p>','post','https://old-shop.example.test/?p=10');
CREATE TABLE `wp_postmeta` (
  `meta_id` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `post_id` bigint(20) unsigned NOT NULL DEFAULT 0,
  `meta_key` varchar(255) DEFAULT NULL,
  `meta_value` longtext DEFAULT NULL,
  PRIMARY KEY (`meta_id`)
) ENGINE=InnoDB;
INSERT INTO `wp_postmeta` (`meta_id`, `post_id`, `meta_key`, `meta_value`) VALUES
(20, 10, '_elementor_data', '[{"id":"a1","settings":{"image":{"url":"https:\\/\\/www.new-shop.example.test\\/wp-content\\/uploads\\/2026\\/11\\/hero.jpg"}}}]'),
(21, 10, '_thumbnail_id', '12'),
(22, 10, '_note', 'CafÃ© menu'),
(23, 10, '_empty', NULL);
