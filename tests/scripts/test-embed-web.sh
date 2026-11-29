#!/usr/bin/env bash
#
#  test-embed-web.sh
#  raspir-blaster tests
#
#  Created by Thomas Bonk on 2026-11-29.
#  Copyright 2026 Thomas Bonk <thomas@meandmymac.de>
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

# Tests for scripts/embed-web.sh. Run by "make test".

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$ROOT/scripts/embed-web.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
failures=0
count=0

fail() {
    printf '[FAIL] %s\n' "$1"
    failures=$((failures + 1))
}

# expect_reject <name> <page content>
expect_reject() {
    count=$((count + 1))
    printf '%s' "$2" > "$WORK/page.html"
    if "$SCRIPT" "$WORK/page.html" "$WORK/reject.h" > /dev/null 2>&1; then
        fail "$1: accepted"
    fi
    if [[ -e "$WORK/reject.h" ]]; then
        fail "$1: header written"
        rm -f "$WORK/reject.h"
    fi
}

# A good page is accepted, and its bytes and length end up in the header.
count=$((count + 1))
printf '<!doctype html><p>Open http://pi-zero-ir.local/ in your browser</p><a href="#fw">x</a>' > "$WORK/page.html"
if [[ "$("$SCRIPT" "$WORK/page.html" "$WORK/webpage.h")" != "changed" ]]; then
    fail "good page: not reported as changed"
fi
if ! grep -q 's_WebPageLength = 87;' "$WORK/webpage.h" || ! grep -q '0x3c, 0x21' "$WORK/webpage.h"; then
    fail "good page: header content"
fi

# Unchanged input leaves the header alone.
count=$((count + 1))
touch -t 202001010000 "$WORK/webpage.h"
before="$(stat -f %m "$WORK/webpage.h")"
if [[ -n "$("$SCRIPT" "$WORK/page.html" "$WORK/webpage.h")" ]]; then
    fail "unchanged page: reported as changed"
fi
if [[ "$(stat -f %m "$WORK/webpage.h")" != "$before" ]]; then
    fail "unchanged page: header rewritten"
fi

# Exactly at the budget is fine, one byte over is not (the stripped page
# ends with a newline).
count=$((count + 1))
head -c 40959 /dev/zero | tr '\0' 'a' > "$WORK/page.html"
"$SCRIPT" "$WORK/page.html" "$WORK/budget.h" > /dev/null 2>&1 || fail "40960 bytes: rejected"
expect_reject "40961 bytes" "$(head -c 40960 /dev/zero | tr '\0' 'a')"

# Indentation, blank lines, HTML comments and // comment lines are stripped;
# so is a reference to another host inside a comment.
count=$((count + 1))
printf '<!--\n  header src="https://x"\n-->\n<p>\n\n    <b>x</b>\n  // note\n  let a = 1; // kept\n<!-- one line -->\n' > "$WORK/page.html"
"$SCRIPT" "$WORK/page.html" "$WORK/strip.h" > /dev/null 2>&1 || fail "stripping: rejected"
expected="$(printf '<p>\n<b>x</b>\nlet a = 1; // kept\n' | xxd -i)"
if ! grep -qF "s_WebPageLength = $(printf '<p>\n<b>x</b>\nlet a = 1; // kept\n' | wc -c | tr -d ' ');" "$WORK/strip.h" \
   || ! grep -qF "$(echo "$expected" | head -1)" "$WORK/strip.h"; then
    fail "stripping: content"
fi

expect_reject "external script"     '<script src="https://cdn.example.com/x.js"></script>'
expect_reject "external stylesheet" "<link rel=stylesheet href='http://example.com/a.css'>"
expect_reject "protocol-relative"   '<img src=//example.com/a.png>'
expect_reject "css url"             '<style>body{background:url( "https://example.com/a.png")}</style>'
expect_reject "css url relative"    '<style>body{background:url(//example.com/a.png)}</style>'
expect_reject "css import"          '<style>@import "a.css";</style>'
expect_reject "upper case"          '<SCRIPT SRC="HTTPS://example.com/x.js"></SCRIPT>'

printf '%d embed-web tests, %d failed\n' "$count" "$failures"
[[ $failures -eq 0 ]]
