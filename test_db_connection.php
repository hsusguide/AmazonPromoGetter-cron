<?php
// test_db_connection.php
// A minimal script to verify PDO can connect to your amazon_promos database.

// === CONFIGURATION (fill these in) ===
$host     = '127.0.0.1';                   // usually localhost or 127.0.0.1 on Hostinger
$dbname   = 'u800998361_amazon_promos';    // your database name
$user     = 'u800998361_hsusguide';                  // your DB username
$password = 'ceech335Hostinger!';       // your DB password

// -------------------------------------
try {
    // Set up DSN and options
    $dsn     = "mysql:host={$host};dbname={$dbname};charset=utf8mb4";
    $options = [
        PDO::ATTR_ERRMODE            => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
    ];

    // Attempt the connection
    $pdo = new PDO($dsn, $user, $password, $options);

    // If we reach here, it worked!
    echo "✅ Successfully connected to MySQL database '{$dbname}' at {$host}\n";

} catch (PDOException $e) {
    // Connection failed
    echo "❌ Connection failed: " . $e->getMessage() . "\n";
    exit(1);
}
