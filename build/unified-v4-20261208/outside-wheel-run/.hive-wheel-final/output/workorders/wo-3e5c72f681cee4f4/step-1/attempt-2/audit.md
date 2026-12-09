# Site audit

Action: `styles`

Scope: index.html local href/src/poster/data; styles adds inline and linked CSS url() one level; no srcset, imports, generated URLs, or nested page traversal

| Source | Reference | Resolved path | Status |
|---|---|---|---|
| css:style.css | `pic.svg` | `pic.svg` | present |
| html | `missing.png` | `missing.png` | missing |
| html | `style.css` | `style.css` | present |

## External references

- None

## Coverage

CSS `url()` level examined: yes
CSS files: `style.css`
