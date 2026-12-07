<?php

declare(strict_types=1);

namespace Relay;

use RuntimeException;

final class Problem extends RuntimeException
{
    /** @param array<string, string> $fields */
    public function __construct(
        public readonly int $status,
        string $message,
        public readonly array $fields = [],
    ) {
        parent::__construct($message);
    }

    public static function field(string $field, string $message): self
    {
        return new self(422, $message, [$field => $message]);
    }
}
