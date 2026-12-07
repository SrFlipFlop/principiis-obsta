<?php

declare(strict_types=1);

namespace Relay;

final class Uploads
{
    private const MAX_SIZE = 3 * 1024 * 1024;

    public static function checkPostSize(): void
    {
        $postLimit = ini_parse_quantity(ini_get('post_max_size'));
        if ($postLimit > 0 && (int) ($_SERVER['CONTENT_LENGTH'] ?? 0) > $postLimit) {
            throw new Problem(413, 'The upload request is too large.');
        }
    }

    /** @return list<array{filename: string, size: int, bytes: string}> */
    public static function read(int $limit): array
    {
        if (array_diff_key($_FILES, ['files' => true])) {
            throw Problem::field('files', 'Send attachments using the files[] field.');
        }
        $field = $_FILES['files'] ?? null;
        if ($field === null) {
            return [];
        }

        $errors = $field['error'];
        $indices = is_array($errors) ? array_keys($errors) : [null];
        $files = [];
        foreach ($indices as $index) {
            $error = $index === null ? $errors : $errors[$index];
            if ($error === UPLOAD_ERR_NO_FILE) {
                continue;
            }
            if (count($files) === $limit) {
                throw Problem::field('files', $limit === 1
                    ? 'Attach at most one file to a new ticket.'
                    : 'Attach up to three files per message.');
            }
            $filename = $index === null ? $field['full_path'] : ($field['full_path'][$index] ?? null);
            $size = $index === null ? $field['size'] : ($field['size'][$index] ?? null);
            $path = $index === null ? $field['tmp_name'] : ($field['tmp_name'][$index] ?? null);
            if ($error !== UPLOAD_ERR_OK || !is_string($filename) || $filename === ''
                || preg_match('//u', $filename) !== 1 || !is_int($size) || $size < 1 || $size > self::MAX_SIZE
                || !is_string($path) || !is_uploaded_file($path)) {
                throw Problem::field('files', 'Each attachment must have a valid filename and be between 1 byte and 3 MiB.');
            }
            $bytes = file_get_contents($path);
            if ($bytes === false || strlen($bytes) !== $size) {
                throw Problem::field('files', 'An attachment could not be read. Select the file and try again.');
            }
            $files[] = ['filename' => $filename, 'size' => $size, 'bytes' => $bytes];
        }
        return $files;
    }
}
