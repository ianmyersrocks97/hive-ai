Classify and resolve raw references of a website into a reference table, honouring each HTML page's `<base href>` (contract 1.1.0).
Fixture author: a conductor-side agent (not Ian); the suite was written independently of any adapter.

Input env: {"files":[{"name":N,"format":"base64","data":B64},...]}, exactly 2 files in arbitrary order. Each `data` is base64 of a UTF-8 JSON document. File names and order tell you nothing: tell the two documents apart by their "schema" field.
- the TABLE: {"schema":"raw-ref-table-v1","commit":STR,"pages":INT,"refs":[{"kind":K,"page":P,"raw":R},...]} (ignore other top-level fields). P is a site-root page path (no leading slash, "/" separated, case-sensitive); R is a reference exactly as written in the page.
- the PAGES: {"schema":"site-pages-v1","commit":STR,"pages":[{"path":P,"text":T},...]} (ignore other top-level fields; page order arbitrary).
Output the plain text ERROR if the files are not exactly one TABLE and one PAGES document, the two "commit" values differ, a JSON text is invalid, a "commit" is not a string, the TABLE "pages" is not an integer, the TABLE "refs" is not a list of objects whose kind, page and raw are all strings, the PAGES "pages" is not a list of {path,text} string pairs, or two PAGES entries share a path.

Classification and resolution of one row, from raw R, page path P and the page's base (below), are exactly the 1.0.0 rules, repeated here:
- R starts with `#`: "anchor". R starts with `//`: "external".
- R starts with a scheme (a letter, then letters, digits, `+`, `-` or `.`, then `:`): "external" if the scheme is http or https (any case), else "scheme" (mailto, tel, data, javascript, blob ...).
- Otherwise cut R at the first `?` or `#` and keep the part before it (the path part). If it is empty: "anchor".
- Otherwise it is a site path. Percent-decode it (each % followed by two hex digits is one byte; the bytes are UTF-8; a stray % stays as written; undecodable bytes become U+FFFD). Then resolve: if the path starts with `/`, start at the site root, else at the START DIRECTORY (1.0.0: the directory of P, i.e. P without its last segment; with a base, see below). Split on `/`; ignore empty segments and `.`; `..` removes the last segment, and if there is none the class is "escapes-root" (target null). Any other segment is appended. Decoding happens before the split, so `%2e%2e` acts like `..`. Letter case never changes; every character outside %-escapes is kept as written.
- Otherwise class "local". If the decoded path ends in `/`, or its last segment is `.` or `..`, the target is the segments joined with `/` plus a final `/` (the site root is "/"); else the segments joined with `/`, no leading or trailing slash. Non-local classes have target null.

The base of a page (new in 1.1.0). The row's page P has a base only if P ends (any letter case) in .html or .htm AND a PAGES entry has path exactly P. A CSS page (.css), any other page, and a row whose page is not among the PAGES entries never has a base: those rows resolve as in 1.0.0.
Finding it, in the text T of that PAGES entry (case-insensitive):
1. Delete comments `<!-- ... -->` (unterminated: to the end), then the body of each `<script ...>` up to `</script>` (unterminated: to the end); the script start tag stays.
2. Scan start tags left to right. A start tag is `<` + letter + text up to the first `>`. The body of a `<style ...>` start tag up to `</style>` (unterminated: to the end) is skipped, never scanned for tags. Only a start tag whose name is exactly `base` counts (the name is the text after `<` up to the first whitespace, `/` or `>`; so `<basefont>` and `<base-x>` are not a base).
3. In a base start tag read the attribute href as `href="v"` or `href='v'` (spaces around `=` allowed; `href` must follow whitespace, a quote or `/`; the first such attribute of the tag; an unquoted value is not read). The FIRST base start tag that has a readable href attribute decides; later base tags are ignored, and so are base tags with no readable href. Trim ASCII whitespace from v (space, tab, LF, CR, FF) to get B.
4. If B is empty, or no base tag has an href: no base.
Interpreting B: classify B as a reference with the rules above, for page P, and then:
- B classifies "anchor" (starts with `#`, or its path part is empty, e.g. `?x`): no base.
- B classifies "external" or "scheme" (B starts with `//` or a scheme): the page's base class is that class (external or scheme); no site directory exists.
- B classifies "escapes-root" (its path climbs above the root, resolved from P's directory as an ordinary reference): the page's base class is "escapes-root".
- B classifies "local": the base directory is the segment list of B's resolved target if the decoded path part of B ends in `/` or its last segment is `.` or `..` (a directory); otherwise the target without its last segment (a base without a trailing slash drops its last segment, as a browser does). The base directory can be the root (empty segment list).
Effect on the page's rows (every kind of row of that page: href, src, srcset, css-url):
- Row classes anchor, external and scheme are unchanged (decided from R alone). A site path starting with `/` is unchanged (it starts at the root).
- A RELATIVE site path (path part non-empty and not starting with `/`) then:
  - base directory D: resolve starting at D instead of the directory of P (everything else unchanged, including "escapes-root" when `..` has nothing left to remove);
  - base class external, scheme or escapes-root: the row's class is that base class and its target is null (no resolving);
  - no base: as in 1.0.0.
- The base tag's own row. Rows come from a scan that also lists the `href` of the `<base>` tag itself, and that href is relative to the page's own address, not to the base. So when the page has a base (a directory or a class), the FIRST row of that page in TABLE order whose kind is "href" and whose raw is exactly B (the trimmed value found above) is resolved exactly as in 1.0.0, from the directory of P with no base. Only that one row is exempt: any other row, including a later row with the same raw, follows the rules above.

Output ONE string: json.dumps(obj, sort_keys=True, separators=(",", ":")) of
{"schema":"ref-table-v1","commit":COMMIT,"pages":PAGES,"refs":[{"class":C,"kind":K,"page":P,"raw":R,"target":T},...]}
commit and pages are copied from the TABLE; refs has one row per TABLE row, in the TABLE order, kind, page and raw copied unchanged. The PAGES document only supplies bases; its entry count is not compared with "pages".

Examples.
1. The real MOM shape. PAGES has path "play/x/index.html" with text `<!doctype html><base href="../../tv/"><link href="atmosphere.css">`. Base: B = `../../tv/` resolved from directory play/x: remove x, remove play, add tv, trailing slash: directory "tv". TABLE rows on that page: raw "../../tv/" (kind href; the base tag's own row, first row equal to B) -> local, "tv/" (resolved from play/x with no base); raw "atmosphere.css" -> local, "tv/atmosphere.css" (1.0.0 would give play/x/atmosphere.css); "../games/fuel/" -> local, "games/fuel/"; "/css/a.css" -> local, "css/a.css" (root-absolute unchanged); "#top" -> anchor; "../../x" -> escapes-root (from tv, the second `..` has nothing left).
2. Page "docs/g.html" text `<!-- <base href="zz/"> --><BASE target=_blank><base HREF = 'img/pic'><base href="other/">`: the commented tag is deleted, the base without href is skipped, the first base with href decides: B `img/pic` has no trailing slash, resolves from docs to docs/img/pic, drops its last segment: directory "docs/img". Row "a.png?v=1" -> local "docs/img/a.png"; "../b.png" -> local "docs/b.png".
3. Page "a/b.html" text `<base href="https://cdn.example.com/x/">`: base class external. Row "m.png" -> external, null; "/m.png" -> local "m.png"; "https://e.com/q" -> external; "?q=1" -> anchor. With `<base href="../../up/">` instead (climbs above the root from directory a): every relative row of the page -> escapes-root, null. With `<base href="">`: no base, rows as in 1.0.0.
