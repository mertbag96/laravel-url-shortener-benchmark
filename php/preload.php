<?php

// OPcache preloading for the PHP-FPM "preload" variant: compiles the framework and
// app classes into shared memory once, when PHP-FPM starts. opcache_compile_file
// only compiles, it runs nothing, so a class whose parent isn't preloaded yet is
// skipped with a warning instead of failing the start.

$root = '/Users/mb/Herd/laravel-php-url-shortener';

$directories = [
    $root.'/app',
    $root.'/vendor/laravel/framework/src/Illuminate',
    $root.'/vendor/inertiajs/inertia-laravel/src',
    $root.'/vendor/symfony/http-foundation',
    $root.'/vendor/symfony/http-kernel',
    $root.'/vendor/symfony/routing',
    $root.'/vendor/nesbot/carbon/src',
];

foreach ($directories as $directory) {
    if (! is_dir($directory)) {
        continue;
    }

    $files = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($directory, FilesystemIterator::SKIP_DOTS));

    foreach ($files as $file) {
        $path = $file->getPathname();

        if (str_ends_with($path, '.php') && ! str_contains($path, '/Tests/') && ! str_contains($path, '/Testing/')) {
            @opcache_compile_file($path);
        }
    }
}
