# Site audit

Action: `styles`

Scope: index.html local href/src/poster/data; styles adds inline and linked CSS url() one level; no srcset, imports, generated URLs, or nested page traversal

| Source | Reference | Resolved path | Status |
|---|---|---|---|
| css:main.css | `image.svg` | `image.svg` | present |
| html | `main.css` | `main.css` | present |

## External references

- None

## Coverage

CSS `url()` level examined: yes
CSS files: `main.css`
