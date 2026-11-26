Extract every reference from the pages of a website snapshot into a reference table.

Fixture author: a conductor-side agent (not Ian). The suite was written independently of any adapter and of any tool; ground truth is by construction.

Input env: {"files":[{"name":NAME,"format":"base64","data":BASE64}]} with exactly 1 file. Its `data` is the base64 text of a UTF-8 JSON document (any whitespace):
{"schema":"site-pages-v1","commit":STR,"pages":[{"path":P,"text":T},...],...}. Other top-level fields (such as "subset") may be present: ignore them. `path` is the page's site-root path (no leading slash, "/" separated, case-sensitive); `text` is the page source. Page order is arbitrary. The file name tells you nothing.
Output ERROR (the plain text, not JSON) if there is not exactly one file, the document is not valid JSON, its "schema" is not "site-pages-v1", "commit" is not a string, "pages" is not a list of {path,text} string pairs, or two pages share a path.

Which pages are read: a page whose path ends (any letter case) in .html or .htm is HTML; one ending in .css is CSS; every other page contributes no rows (it still counts in "pages").

References in an HTML page, in source order (the rows of one page keep this order):
1. Comments `<!-- ... -->` are skipped whole (an unterminated comment runs to the end of the text).
2. A start tag is `<` followed at once by an ASCII letter, then the tag name (letters, digits, `:` and `-`). Anything else after `<` (end tags `</x>`, `<!doctype>`, a lone `<`) is not a tag. Tag names and attribute names are case-insensitive.
3. Attributes follow the tag name until the closing `>`. ASCII whitespace (space, tab, newline, CR, FF) and `/` between attributes are skipped. An attribute name is a run of characters other than whitespace, quotes, `<`, `>`, `/` and `=`. Then optional whitespace, `=`, optional whitespace, and the value: double-quoted, single-quoted (up to the matching quote; `>` and newlines are allowed inside), or bare (up to the next whitespace or `>`). A name with no `=` has an empty value. An unterminated quote runs to the end of the text. Values are used as written (no entity decoding), with leading and trailing ASCII whitespace removed. An empty value gives no row.
4. On every tag, in attribute order: `href` gives one row of kind "href"; `src` one row of kind "src"; `srcset` is split on `,`, each piece is trimmed, its URL is the piece up to the first whitespace (descriptors such as `2x` or `480w` are dropped), empty pieces are skipped, and each URL is one row of kind "srcset"; `style` is scanned as CSS (below), each url() is one row of kind "css-url". No other attribute is read (not data-src, poster, action, cite ...). Two attributes of the same name on one tag are both read.
5. After a `<script ...>` start tag, everything up to the next `</script` (any case) is skipped, whatever it looks like (also after a self-closing slash). After a `<style ...>` start tag, the text up to the next `</style` (any case) is scanned as CSS, each url() one row of kind "css-url", then skipped. Text outside tags is never read.

References in a CSS page (and in every CSS fragment above): first remove every `/* ... */` comment (an unterminated one runs to the end). Then every occurrence of `url(` (any case), followed by optional whitespace, then a double-quoted string, a single-quoted string, or an unquoted run of characters other than `)`, quotes and whitespace, then optional whitespace and `)`, is one reference whose raw value is the inner text (quotes removed, trimmed). An occurrence that does not fit that shape gives no row. An empty value gives no row. `@import "x"` is not read.

For each reference compute its class and target from the raw value R and the page path P:
- R starts with `#`: class "anchor", target null.
- R starts with `//`: class "external", target null.
- R starts with a scheme (a letter, then letters, digits, `+`, `-` or `.`, then `:`): class "external" when the scheme is http or https (any case), otherwise class "scheme" (mailto, tel, data, javascript, blob ...); target null.
- Otherwise cut R at the first `?` or `#`, whichever comes first, and keep the part before it (the path part). If the path part is empty: class "anchor", target null.
- Otherwise it is a site path. Percent-decode the path part: every `%` followed by two hex digits (any case) is one byte; decode the bytes as UTF-8; a `%` not followed by two hex digits stays as written. Then resolve: if the path starts with `/`, start from the site root, else from the directory of P (P without its last segment). Split on `/`; ignore empty segments and `.`; `..` removes the last segment, and if there is none the reference escapes the site root: class "escapes-root", target null. Any other segment is appended. Percent-decoding happens before the split, so `%2e%2e` acts like `..`. Letter case is never changed.
- A directory reference is one whose decoded path ends in `/` or whose last segment is `.` or `..`. Its target is the segments joined with `/` plus a final `/` (so the site root is "/"). Any other target is the segments joined with `/`, no leading or trailing slash. Class "local".

Output: ONE string, a JSON text written with json.dumps(obj, sort_keys=True, separators=(",", ":")) (default ensure_ascii):
{"schema":"ref-table-v1","commit":COMMIT,"pages":N,"refs":[{"class":C,"kind":K,"page":P,"raw":R,"target":T},...]}
- commit is copied from the input; pages is the number of pages in the input.
- refs: pages in ascending path order (Python string order, code points), each page's references in the order above. Duplicate references are kept, one row per occurrence.
