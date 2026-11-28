Join a site's release change report with the broken-reference report of its newer release, and list the broken references the changes affect.

Fixture author: a conductor-side agent (not Ian). The suite was written independently of any adapter and of any tool; ground truth is by construction.

Input env: {"files":[{"name":NAME,"format":"base64","data":BASE64},...]} with exactly 2 files in arbitrary order. Each `data` is the base64 text of a UTF-8 JSON document (any whitespace). The file names and their order tell you nothing: tell the two documents apart by their "schema" field.
- the BROKEN report has "schema":"broken-refs-v1", "commit":STR, "broken":[{"kind":K,"page":P,"raw":R,"reason":REASON,"target":T},...] (other fields such as "totals" may be present: ignore them). K, P and R are strings. REASON is one of "missing", "case-mismatch", "escapes-root". T is a string (a site-root path with no leading slash, or a directory ending in "/", the root being "/") exactly when REASON is not "escapes-root", and null when it is.
- the CHANGES report has "schema":"release-changes-v1", "older":{"commit":STR,...}, "newer":{"commit":STR,...}, "added":[P,...], "removed":[P,...], "modified":[P,...] (other fields such as "unchanged", "sections" and "totals" may be present: ignore them). The three lists are lists of strings; no path occurs twice in one list, and no path is in two lists.
Output ERROR (the plain text, not JSON) if the two files are not exactly one broken report and one changes report, a document is not valid JSON, "broken" is not a list, a broken row breaks the rule above (a missing field, a non-string K, P, R, REASON or T, an unknown REASON, T null with a reason other than "escapes-root", or T a string with "escapes-root"), "older" or "newer" is not an object with a string "commit", added, removed or modified is not a list of strings, a path is repeated within or across those three lists, or the broken report's "commit" is not the changes report's newer commit (a broken report of the older release, or of any other release, is refused).

A broken row is AFFECTED by the change when at least one of these reasons holds; the row carries every reason that holds, as "affected_by", sorted ascending:
- "page-added": its page is in "added".
- "page-modified": its page is in "modified".
- "target-removed": T is not null and one of its candidate paths is in "removed". The candidates are T itself when T does not end in "/", and D + "/index.html" where D is T without a final "/" (for the root "/", D is empty and the candidate is just "index.html"). So a removed directory index counts for the directory reference, with or without the trailing slash. Matching is exact and case-sensitive: a removed "logo.png" does not affect a row whose target is "Logo.png".
A row whose page is only in "removed" or in none of the lists, and whose target is not removed, is NOT affected. Duplicate rows are each judged on their own (they stay duplicates).

Output: ONE string, a JSON text written with json.dumps(obj, sort_keys=True, separators=(",", ":")):
{"schema":"change-impact-v1","old_commit":C,"new_commit":C,"affected":[{"affected_by":[R,...],"kind":K,"page":P,"raw":R,"reason":REASON,"target":T},...],"unaffected_count":N,"counts":{"page-added":N,"page-modified":N,"target-removed":N}}
- old_commit is older.commit and new_commit is newer.commit of the changes report.
- affected: the affected broken rows, sorted ascending by (page, target with null taken as the empty string, raw, kind, reason), Python string order (code points).
- unaffected_count: the number of broken rows that are not affected (affected + unaffected_count = number of broken rows).
- counts: for each of the three reasons, the number of affected rows that carry it (a row with two reasons counts in both, so the three can add up to more than the number of affected rows). All three keys are always present, 0 when none.
