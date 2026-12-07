<?php

declare(strict_types=1);

namespace Relay;

final class Markdown
{
    private const HEADING = '/^ {0,3}(#{1,6})[ \t]+(.+)$/D';
    private const FENCE = '/^ {0,3}(`{3,}|~{3,})[^\r\n]*$/D';
    private const LIST_ITEM = '/^ {0,3}([-+*]|[0-9]{1,9}[.)])[ \t]+(.+)$/D';

    public static function plainText(string $source): string
    {
        return '<p class="plain-message">' . str_replace(["\r\n", "\r", "\n"], '<br>', self::escape($source)) . '</p>';
    }

    public static function render(string $source): string
    {
        $lines = explode("\n", str_replace(["\r\n", "\r"], "\n", $source));
        $blocks = [];
        $count = count($lines);
        for ($i = 0; $i < $count;) {
            $line = $lines[$i++];
            if (trim($line) === '') {
                continue;
            }
            if (preg_match(self::FENCE, $line, $match)) {
                $closing = '/^ {0,3}' . $match[1][0] . '{' . strlen($match[1]) . ',}[ \t]*$/D';
                $code = [];
                while ($i < $count && !preg_match($closing, $lines[$i])) {
                    $code[] = $lines[$i++];
                }
                $i++;
                $blocks[] = '<pre><code>' . self::escape(implode("\n", $code)) . '</code></pre>';
                continue;
            }
            if (preg_match(self::HEADING, $line, $match)) {
                $tag = 'h' . strlen($match[1]);
                $heading = preg_replace('/[ \t]+#+[ \t]*$/D', '', $match[2]);
                $blocks[] = "<$tag>" . self::inline($heading) . "</$tag>";
                continue;
            }
            if (preg_match(self::LIST_ITEM, $line, $match)) {
                $ordered = strlen($match[1]) > 1;
                $tag = $ordered ? 'ol' : 'ul';
                $start = $ordered ? (int) $match[1] : 1;
                $attribute = $start === 1 ? '' : ' start="' . $start . '"';
                $items = [];
                do {
                    $items[] = '<li>' . self::inline($match[2]) . '</li>';
                    $next = $i < $count && preg_match(self::LIST_ITEM, $lines[$i], $match)
                        && (strlen($match[1]) > 1) === $ordered;
                    if ($next) {
                        $i++;
                    }
                } while ($next);
                $blocks[] = "<$tag$attribute>" . implode('', $items) . "</$tag>";
                continue;
            }
            $paragraph = [self::inline($line)];
            while ($i < $count && !self::startsBlock($lines[$i])) {
                $paragraph[] = self::inline($lines[$i++]);
            }
            $blocks[] = '<p>' . implode("<br>\n", $paragraph) . '</p>';
        }
        return implode("\n", $blocks);
    }

    private static function startsBlock(string $line): bool
    {
        return trim($line) === '' || preg_match(self::HEADING, $line)
            || preg_match(self::FENCE, $line) || preg_match(self::LIST_ITEM, $line);
    }

    private static function inline(string $text, bool $allowLinks = true, int $depth = 0): string
    {
        if ($depth === 4) {
            return self::escape($text);
        }
        $tokens = <<<'REGEX'
            ~\\(?<escaped>[\\`*_\[\]#.!+()\-])|(?<!`)(?<ticks>`{1,2})(?!`)(?<code>.+?)(?<!`)\k<ticks>(?!`)|(?<image>!)?\[(?<label>[^\[\]]+)\]\((?<url>[^\s<>()]+(?:\([^\s<>()]*\)[^\s<>()]*)*)\)|(?<marker>\*\*\*|___|\*\*|__|\*|_)(?!\s)(?<emphasis>.+?)(?<!\s)\k<marker>~u
            REGEX;
        if (!preg_match_all($tokens, $text, $matches, PREG_SET_ORDER | PREG_OFFSET_CAPTURE | PREG_UNMATCHED_AS_NULL)) {
            return self::escape($text);
        }
        $html = '';
        $offset = 0;
        foreach ($matches as $token) {
            [$raw, $position] = $token[0];
            $html .= self::escape(substr($text, $offset, $position - $offset));
            $offset = $position + strlen($raw);
            if ($token['escaped'][0] !== null) {
                $html .= self::escape($token['escaped'][0]);
            } elseif ($token['code'][0] !== null) {
                $html .= '<code>' . self::escape($token['code'][0]) . '</code>';
            } elseif ($token['marker'][0] !== null) {
                $content = self::inline($token['emphasis'][0], $allowLinks, $depth + 1);
                $html .= match (strlen($token['marker'][0])) {
                    1 => "<em>$content</em>",
                    2 => "<strong>$content</strong>",
                    3 => "<strong><em>$content</em></strong>",
                };
            } elseif ($allowLinks && $token['image'][0] === null && self::safeUrl($token['url'][0])) {
                $url = self::escape($token['url'][0]);
                $label = self::inline($token['label'][0], false, $depth + 1);
                $html .= '<a href="' . $url . '">' . $label . '</a>';
            } else {
                $html .= self::escape($raw);
            }
        }
        return $html . self::escape(substr($text, $offset));
    }

    private static function safeUrl(string $url): bool
    {
        if (preg_match('/[\x00-\x20\x7f]/', $url) || str_contains($url, "\\") || str_starts_with($url, '//')) {
            return false;
        }
        if (preg_match('/^[^\/?#]*:/', $url)) {
            return (bool) preg_match('/^(https?:\/\/|mailto:)./i', $url);
        }
        return true;
    }

    private static function escape(string $value): string
    {
        return htmlspecialchars($value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
    }
}
